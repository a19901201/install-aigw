#!/usr/bin/env python3
# 2026-12-15 異動：
#   1. z-ai/glm-5.4 -> google/gemini-4-hydrogen（鎖定 Google AI Studio Flex）
#      provider 只留 only: ["google-ai-studio/flex"] 與 allow_fallbacks: false，
#      不設 zdr、ignore、require_parameters（走 Flex 非零留存節點，依需求關閉 ZDR）。
#      既有 model_info（supports_vision、tokens 上限）保留。
#   2. 新增 deepseek/deepseek-v4.1-flash-1017 作為 1214 的備用部署
#      （同 zdr: true + ignore: ["deepseek"] 規則），並在 router_settings.fallbacks
#      設定 1214 -> 1017。
# 用法：先 --dry-run 預覽（api_key 遮罩），正式執行會自動備份 config.yaml.bak.<timestamp>。
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"

OLD_MODEL = "z-ai/glm-5.4"
NEW_MODEL = "google/gemini-4-hydrogen"
NEW_COMMENT = "  # google/gemini-4-hydrogen：鎖定 Google AI Studio Flex（google-ai-studio/flex），不啟用 ZDR"
FLEX_LINES = [
    '          only: ["google-ai-studio/flex"]',
    "          allow_fallbacks: false",
]

PRIMARY = "deepseek/deepseek-v4.1-flash-1214"
BACKUP = "deepseek/deepseek-v4.1-flash-1017"
BACKUP_COMMENT = "  # deepseek V4.1 Flash（1017 版）：1214 的備用部署，僅由 router_settings.fallbacks 觸發"


def block_bounds(lines, model):
    needle = '- model_name: "%s"' % model
    start = None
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


def replace_glm_block(lines, dry_run):
    start, end = block_bounds(lines, OLD_MODEL)
    if start is None:
        print("  = 找不到 %s（已替換則略過）" % OLD_MODEL)
        return lines, False

    if start > 0 and "glm-5.4" in lines[start - 1]:
        if dry_run:
            print("  ~ 註解 -> %s" % NEW_COMMENT.strip())
        lines[start - 1] = NEW_COMMENT

    lines[start] = '  - model_name: "%s"' % NEW_MODEL
    start, end = block_bounds(lines, NEW_MODEL)

    provider_pos = None
    for idx in range(start, end):
        if lines[idx].strip() == "provider:":
            provider_pos = idx
            break
    if provider_pos is None:
        print("  ! %s 區塊找不到 provider（略過）" % OLD_MODEL)
        return lines, False

    for idx in range(start, end):
        if lines[idx].strip().startswith("model:") and "openrouter/" in lines[idx]:
            lines[idx] = '      model: "openrouter/%s"' % NEW_MODEL
            break

    child_end = provider_pos + 1
    while child_end < end:
        line = lines[child_end]
        if line.strip() and not line.startswith("          "):
            break
        if line.strip().startswith("#"):
            break
        child_end += 1
    lines[provider_pos + 1:child_end] = FLEX_LINES
    if dry_run:
        for line in FLEX_LINES:
            print("  + provider 設定: %s" % line.strip())
    return lines, True


def add_backup_block(lines, dry_run):
    if block_bounds(lines, BACKUP)[0] is not None:
        print("  = %s 已存在（略過）" % BACKUP)
        return lines, False

    start, end = block_bounds(lines, PRIMARY)
    if start is None:
        print("  ! 找不到 %s（略過備用）" % PRIMARY)
        return lines, False

    api_key_line = None
    for idx in range(start, end):
        if lines[idx].strip().startswith("api_key:"):
            api_key_line = lines[idx]
            break
    if api_key_line is None:
        print("  ! %s 區塊找不到 api_key（略過備用）" % PRIMARY)
        return lines, False

    last = end - 1
    while last > start and (
        not lines[last].strip() or lines[last].strip().startswith("#")
    ):
        last -= 1
    insert_at = last + 1

    new_block = [
        "",
        BACKUP_COMMENT,
        '  - model_name: "%s"' % BACKUP,
        "    litellm_params:",
        '      model: "openrouter/%s"' % BACKUP,
        api_key_line,
        "      extra_body:",
        "        provider:",
        '          ignore: ["deepseek"]',
        "          zdr: true",
        "    model_info:",
        "      max_input_tokens: 200000",
        "      max_output_tokens: 65536",
    ]
    lines[insert_at:insert_at] = new_block
    if dry_run:
        print("  + 新增備用區塊: %s（api_key 沿用 1214）" % BACKUP)
    return lines, True


def ensure_fallback(lines, dry_run):
    mapping = '    - %s: ["%s"]' % (PRIMARY, BACKUP)
    if mapping in lines:
        print("  = router_settings.fallbacks 已存在（略過）")
        return lines, False

    if any(line.startswith("router_settings:") for line in lines):
        print("  ! 已有 router_settings 但未設定此 fallback，請人工確認（略過）")
        return lines, False

    idx = None
    for i, line in enumerate(lines):
        if line.startswith("general_settings:"):
            idx = i
            break
    if idx is None:
        print("  ! 找不到 general_settings（略過 fallback）")
        return lines, False

    block = [
        "",
        "router_settings:",
        "  fallbacks:",
        '    - %s: ["%s"]' % (PRIMARY, BACKUP),
        "",
    ]
    lines[idx:idx] = block
    if dry_run:
        print("  + 新增 router_settings.fallbacks: %s -> %s" % (PRIMARY, BACKUP))
    return lines, True


def mask(line):
    line = re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r'(database_url:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r"(master_key:\s*)\S+", r"\1***MASKED***", line)
    return line


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("\n=== 1. glm-5.4 -> gemini-4-hydrogen ===")
    lines, c1 = replace_glm_block(lines, dry_run)
    print("\n=== 2. deepseek 1017 備用部署 ===")
    lines, c2 = add_backup_block(lines, dry_run)
    print("\n=== 3. router_settings.fallbacks ===")
    lines, c3 = ensure_fallback(lines, dry_run)

    changed = c1 or c2 or c3
    if not changed:
        print("\n沒有任何變更。")
        return 0
    if dry_run:
        print("\n--- 變更後 model_list／settings 預覽（遮罩）---")
        for line in lines:
            print(mask(line))
        return 0

    backup = "%s.bak.%s" % (CONFIG, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(CONFIG, backup)
    with open(CONFIG, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n已備份:", backup)
    print("已寫入:", CONFIG)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
