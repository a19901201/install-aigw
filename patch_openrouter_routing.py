#!/usr/bin/env python3
# 修改 litellm 的 config.yaml：以「ZDR 參數 + ignore 清單」雙重限制路由，
# 確保原廠節點（Z.AI、DeepSeek）不會被選中。
#   z-ai/glm-5.3             -> provider.zdr: true + provider.ignore: ["z-ai"]（保留 require_parameters）
#   z-ai/glm-5.3-flash       -> provider.zdr: true + provider.ignore: ["z-ai"]
#   deepseek/deepseek-v4.1-flash-1214 -> provider.zdr: true + provider.ignore: ["deepseek"]
#   deepseek/deepseek-v4.1-flash-1017 -> provider.zdr: true + provider.ignore: ["deepseek"]（1214 備用部署）
# 第一層：zdr 只放行零資料留存節點；第二層：ignore 明確排除原廠 slug。
# google/gemini-4-hydrogen 改鎖定 Google AI Studio Flex（不啟用 ZDR），由 migrate_gemini_flex.py 維護。
# 先用 --dry-run 預覽差異，正式寫入時自動備份成 config.yaml.bak.<timestamp>。
# OpenRouter 欄位定義：
# https://openrouter.ai/docs/guides/routing/provider-selection#zero-data-retention-enforcement
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"

# 模型 -> 要排除的原廠 provider slug
ROUTING = {
    "z-ai/glm-5.3": "z-ai",
    "z-ai/glm-5.3-flash": "z-ai",
    "deepseek/deepseek-v4.1-flash-1214": "deepseek",
    "deepseek/deepseek-v4.1-flash-1017": "deepseek",
}

ZDR_LINE = "          zdr: true"


def ignore_line(slug):
    return '          ignore: ["%s"]' % slug


def block_bounds(lines, model):
    """回傳 (起始行, 結束行[不含])；找不到回傳 (None, None)。"""
    start = None
    needle = '- model_name: "%s"' % model
    for idx, line in enumerate(lines):
        if line.strip() == needle:
            start = idx
            break
    if start is None:
        return None, None
    end = len(lines)
    for idx in range(start + 1, len(lines)):
        stripped = lines[idx]
        if (
            stripped.startswith("  - model_name:")
            or stripped.startswith("general_settings:")
            or stripped.startswith("router_settings:")
        ):
            end = idx
            break
    return start, end


def apply_routing(lines, model, slug, dry_run):
    """確保模型區塊同時有 provider.zdr: true 與 provider.ignore: [slug]。"""
    start, end = block_bounds(lines, model)
    if start is None:
        print("  ! 找不到模型區塊（略過）:", model)
        return lines, False

    block = lines[start:end]
    has_zdr = any(re.match(r"^\s+zdr:\s*true", line) for line in block)
    has_ignore = any(slug in (line or "") for line in block if re.match(r"^\s+ignore:", line))

    missing = []
    if not has_zdr:
        missing.append(ZDR_LINE)
    if not has_ignore:
        missing.append(ignore_line(slug))

    if not missing:
        print("  = 已有 zdr + ignore（略過）:", model)
        return lines, False

    # 既有 provider 區塊：接在 provider: 下一行依序補齊
    provider_pos = None
    for idx in range(start, end):
        if lines[idx].strip() == "provider:":
            provider_pos = idx
            break
    if provider_pos is not None:
        for offset, line in enumerate(missing):
            if dry_run:
                print("  + 插入(provider 內): %s" % line.strip())
            lines.insert(provider_pos + 1 + offset, line)
        return lines, True

    # 完全沒有 provider 區塊：接在 api_key 行之後補上 extra_body
    insert_at = None
    for idx in range(start, end):
        if lines[idx].strip().startswith("api_key:"):
            insert_at = idx + 1
    if insert_at is None:
        print("  ! 找不到 api_key 行（略過）:", model)
        return lines, False

    new_lines = ["      extra_body:", "        provider:"] + missing
    if dry_run:
        for line in new_lines:
            print("  + 插入: %s" % line.strip())
    for offset, line in enumerate(new_lines):
        lines.insert(insert_at + offset, line)
    return lines, True


def mask(line):
    return re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    changed_any = False
    for model, slug in ROUTING.items():
        print("\n=== %s（ignore: %s）===" % (model, slug))
        lines, changed = apply_routing(lines, model, slug, dry_run)
        changed_any = changed_any or changed

    if not changed_any:
        print("\n沒有任何變更。")
        return 0

    if dry_run:
        print("\n--- 變更後 model_list 預覽（api_key 已遮罩）---")
        for line in lines:
            if line.startswith("general_settings:"):
                break
            print(mask(line))
        return 0

    backup = "%s.bak.%s" % (CONFIG, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(CONFIG, backup)
    # 原地寫入（不使用 os.replace），維持 bind mount 的 inode
    with open(CONFIG, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n已備份:", backup)
    print("已寫入:", CONFIG)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
