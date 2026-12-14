#!/usr/bin/env python3
# 修改 litellm 的 config.yaml：以 OpenRouter 的 ZDR（零資料留存）參數限制路由，
# 取代過去逐一把原廠節點寫進 ignore 清單的做法。
#   z-ai/glm-5.3             -> provider.zdr: true（保留 require_parameters）
#   z-ai/glm-5.3-flash       -> provider.zdr: true
#   z-ai/glm-5.4             -> provider.zdr: true（保留 require_parameters）
#   deepseek/deepseek-v4.1-flash-1017 -> 更名為 ...-1214 並改為 provider.zdr: true
# zdr 只放行零留存節點，原廠 DeepSeek／Z.AI 會因保留政策自然被排除，
# 不必再維護 ignore slug 清單。官方文件：
# https://openrouter.ai/docs/guides/routing/provider-selection#zero-data-retention-enforcement
# （欄位為 provider.zdr，boolean；可與 require_parameters 併用）
# 先用 --dry-run 預覽差異，正式寫入時自動備份成 config.yaml.bak.<timestamp>。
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
        "  # z-ai 旗艦版：排除原廠 Z.AI 節點，改走第三方節點（保留 require_parameters 以維持工具呼叫）",
        "  # z-ai 旗艦版：以 ZDR 參數限制僅走零留存節點（保留 require_parameters 以維持工具呼叫）",
    ),
    (
        "  # glm-5.3-flash：排除原廠 Z.AI 節點，走第三方節點（多模態低成本版）",
        "  # glm-5.3-flash：以 ZDR 參數限制僅走零留存節點（多模態低成本版）",
    ),
    (
        "  # deepseek V4.1 Flash（1017 版）：具名登錄，且排除原廠 DeepSeek 節點",
        "  # deepseek V4.1 Flash（1214 版）：具名登錄，且以 ZDR 參數限制僅走零留存節點",
    ),
    (
        "  # glm-5.4：排除原廠 Z.AI 節點，走第三方節點（保留 require_parameters 維持工具呼叫）",
        "  # glm-5.4：以 ZDR 參數限制僅走零留存節點（保留 require_parameters 維持工具呼叫）",
    ),
]

# 要改成 zdr 的模型（含更名後的 deepseek）
ZDR_MODELS = [
    "z-ai/glm-5.3",
    "z-ai/glm-5.3-flash",
    "z-ai/glm-5.4",
    NEW_MODEL,
]

IGNORE_RE = re.compile(r"^\s+ignore:\s*\[")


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


def apply_zdr(lines, model, dry_run):
    """移除 ignore 清單，改為 provider.zdr: true；保留 require_parameters 等既有設定。"""
    start, end = block_bounds(lines, model)
    if start is None:
        print("  ! 找不到模型區塊（略過）:", model)
        return lines, False

    block = lines[start:end]
    if any(re.match(r"^\s+zdr:\s*true", line) for line in block):
        print("  = 已有 zdr 設定（略過）:", model)
        return lines, False

    ignore_idx = [i for i in range(start, end) if IGNORE_RE.match(lines[i])]
    if ignore_idx:
        first = ignore_idx[0]
        for idx in reversed(ignore_idx):
            if dry_run:
                print("  - 移除: %s" % lines[idx].strip())
            del lines[idx]
            if idx < first:
                first -= 1
        if dry_run:
            print("  + 插入: zdr: true")
        lines.insert(first, "          zdr: true")
        return lines, True

    # 沒有 ignore 但有 provider 區塊：直接補 zdr
    for idx in range(start, end):
        if lines[idx].strip() == "provider:":
            if dry_run:
                print("  + 插入(provider 內): zdr: true")
            lines.insert(idx + 1, "          zdr: true")
            return lines, True

    # 完全沒有 provider 區塊：接在 api_key 行之後補上 extra_body
    insert_at = None
    for idx in range(start, end):
        if lines[idx].strip().startswith("api_key:"):
            insert_at = idx + 1
    if insert_at is None:
        print("  ! 找不到 api_key 行（略過）:", model)
        return lines, False

    new_lines = ["      extra_body:", "        provider:", "          zdr: true"]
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
    for model in ZDR_MODELS:
        print("\n=== %s ===" % model)
        lines, changed = apply_zdr(lines, model, dry_run)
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
