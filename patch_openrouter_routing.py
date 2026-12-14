#!/usr/bin/env python3
# 修改 litellm 的 config.yaml：以「ZDR 參數 + ignore 清單」雙重限制路由，
# 確保原廠節點（Z.AI、DeepSeek）不會被選中。
#   z-ai/glm-5.3             -> provider.zdr: true + provider.ignore: ["z-ai"]（保留 require_parameters）
#   z-ai/glm-5.3-flash       -> provider.zdr: true + provider.ignore: ["z-ai"]
#   z-ai/glm-5.4             -> provider.zdr: true + provider.ignore: ["z-ai"]（保留 require_parameters）
#   deepseek/deepseek-v4.1-flash-1214 -> provider.zdr: true + provider.ignore: ["deepseek"]
# 第一層：zdr 只放行零資料留存節點；第二層：ignore 明確排除原廠 slug。
# 另可把舊名 deepseek-v4.1-flash-1017 就地更名為 1214（已更名時會略過）。
# 先用 --dry-run 預覽差異，正式寫入時自動備份成 config.yaml.bak.<timestamp>。
# OpenRouter 欄位定義：
# https://openrouter.ai/docs/guides/routing/provider-selection#zero-data-retention-enforcement
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"

OLD_MODEL = "deepseek/deepseek-v4.1-flash-1017"
NEW_MODEL = "deepseek/deepseek-v4.1-flash-1214"

# 註解位於 model_name 之前，屬區塊外，需在全檔層級替換
COMMENTS = [
    (
        "  # z-ai 旗艦版：以 ZDR 參數限制僅走零留存節點（保留 require_parameters 以維持工具呼叫）",
        "  # z-ai 旗艦版：ZDR 參數＋ignore 原廠 Z.AI 節點（雙重保險，保留 require_parameters 以維持工具呼叫）",
    ),
    (
        "  # glm-5.3-flash：以 ZDR 參數限制僅走零留存節點（多模態低成本版）",
        "  # glm-5.3-flash：ZDR 參數＋ignore 原廠 Z.AI 節點（雙重保險，多模態低成本版）",
    ),
    (
        "  # deepseek V4.1 Flash（1214 版）：具名登錄，且以 ZDR 參數限制僅走零留存節點",
        "  # deepseek V4.1 Flash（1214 版）：具名登錄，ZDR 參數＋ignore 原廠 DeepSeek 節點（雙重保險）",
    ),
    (
        "  # glm-5.4：以 ZDR 參數限制僅走零留存節點（保留 require_parameters 維持工具呼叫）",
        "  # glm-5.4：ZDR 參數＋ignore 原廠 Z.AI 節點（雙重保險，保留 require_parameters 維持工具呼叫）",
    ),
]

# 模型 -> 要排除的原廠 provider slug
ROUTING = {
    "z-ai/glm-5.3": "z-ai",
    "z-ai/glm-5.3-flash": "z-ai",
    "z-ai/glm-5.4": "z-ai",
    NEW_MODEL: "deepseek",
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
        if stripped.startswith("  - model_name:") or stripped.startswith("general_settings:"):
            end = idx
            break
    return start, end


def rename_model(lines, dry_run):
    """把舊版 deepseek 的 model_name 與 litellm_params.model 一併更名。"""
    changed = False
    for idx, line in enumerate(lines):
        if OLD_MODEL in line:
            if dry_run:
                print("  ~ 更名: %s -> %s" % (OLD_MODEL, NEW_MODEL))
            lines[idx] = line.replace(OLD_MODEL, NEW_MODEL)
            changed = True
    if not changed:
        print("  = 已無 %s（略過更名）" % OLD_MODEL)
    return lines, changed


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


def apply_comments(lines, dry_run):
    changed = False
    for old, new in COMMENTS:
        if old not in lines:
            print("  ! 註解未命中（略過）: %s" % old.strip())
            continue
        pos = lines.index(old)
        if dry_run:
            print("  ~ 註解: %s" % new.strip())
        lines[pos] = new
        changed = True
    return lines, changed


def mask(line):
    return re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("\n=== 註解 ===")
    lines, comment_changed = apply_comments(lines, dry_run)

    print("\n=== 更名 %s -> %s ===" % (OLD_MODEL, NEW_MODEL))
    lines, rename_changed = rename_model(lines, dry_run)

    changed_any = comment_changed or rename_changed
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
