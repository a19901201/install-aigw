#!/usr/bin/env python3
# 2026-12-16 異動：新增 chatgpt/gpt-6.3-astra（ChatGPT Pro 訂閱，Codex OAuth）
#   - litellm_params.chatgpt_auth_file 指向 /app/data/chatgpt-auth/acct1.json
#   - 單價採 API 牌價 2 折估算（會計入成員每日額度；詳見 patch_chatgpt_pricing.py）
#   - model_info 補 mode: responses、supports_vision、tokens 上限
#   - router_settings 補 allowed_fails 與 cooldown_time（保留既有 fallbacks）
# 用法：先 --dry-run 預覽（機密遮罩），正式執行自動備份 config.yaml.bak.<timestamp>。
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"

MODEL = "chatgpt/gpt-6.3-astra"
AUTH_FILE = "/app/data/chatgpt-auth/acct1.json"

MODEL_BLOCK = [
    "  # chatgpt/gpt-6.3-astra：ChatGPT Pro 訂閱（Codex OAuth），單價為 API 牌價 2 折估算",
    '  - model_name: "%s"' % MODEL,
    "    litellm_params:",
    '      model: "%s"' % MODEL,
    '      chatgpt_auth_file: "%s"' % AUTH_FILE,
    "      input_cost_per_token: 0.0000016",
    "      output_cost_per_token: 0.000008",
    "      input_cost_per_token_above_272k_tokens: 0.0000032",
    "      output_cost_per_token_above_272k_tokens: 0.000012",
    "      cache_read_input_token_cost: 0.00000008",
    "      cache_creation_input_token_cost: 0.000002",
    "    model_info:",
    "      mode: responses",
    "      supports_vision: true",
    "      max_input_tokens: 922000",
    "      max_output_tokens: 128000",
]

ROUTER_SETTINGS = (("allowed_fails", "3"), ("cooldown_time", "60"))


def mask(line):
    line = re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r'(database_url:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r"(master_key:\s*)\S+", r"\1***MASKED***", line)
    return line


def add_model_block(lines, dry_run):
    for line in lines:
        if line.strip() == '- model_name: "%s"' % MODEL:
            print("  = %s 已存在（略過）" % MODEL)
            return lines, False

    insert_at = None
    for i, line in enumerate(lines):
        if line.startswith("router_settings:") or line.startswith("general_settings:"):
            insert_at = i
            break
    if insert_at is None:
        print("  ! 找不到插入點（router_settings／general_settings）")
        return lines, False

    while insert_at > 0 and not lines[insert_at - 1].strip():
        insert_at -= 1

    block = [""] + MODEL_BLOCK
    lines[insert_at:insert_at] = block
    if dry_run:
        for line in block:
            if line:
                print("  + %s" % line.strip())
    return lines, True


def ensure_router_settings(lines, dry_run):
    start = None
    for i, line in enumerate(lines):
        if line.startswith("router_settings:"):
            start = i
            break
    if start is None:
        print("  ! 找不到 router_settings")
        return lines, False

    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].strip() and not lines[i].startswith(" "):
            end = i
            break

    changed = False
    insert_at = start + 1
    for name, value in ROUTER_SETTINGS:
        pattern = re.compile(r"^  %s:\s*\S+\s*$" % name)
        found = None
        for i in range(start + 1, end):
            if pattern.match(lines[i]):
                found = i
                break
        desired = "  %s: %s" % (name, value)
        if found is not None:
            if lines[found] != desired:
                if dry_run:
                    print("  ~ 更新: %s" % desired.strip())
                lines[found] = desired
                changed = True
            continue
        if dry_run:
            print("  + 插入: %s" % desired.strip())
        lines.insert(insert_at, desired)
        end += 1
        insert_at += 1
        changed = True
    if not changed:
        print("  = router_settings 已符合（略過）")
    return lines, changed


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("\n=== 1. 新增 %s 具名模型 ===" % MODEL)
    lines, c1 = add_model_block(lines, dry_run)
    print("\n=== 2. router_settings 冷卻參數 ===")
    lines, c2 = ensure_router_settings(lines, dry_run)

    if not (c1 or c2):
        print("\n沒有任何變更。")
        return 0

    if dry_run:
        print("\n--- 變更後 config.yaml 預覽（機密遮罩）---")
        for line in lines:
            print(mask(line))
        return 0

    backup = "%s.bak.%s" % (CONFIG, time.strftime("%Y%m%d%H%M%S"))
    shutil.copy2(CONFIG, backup)
    with open(CONFIG, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n已備份:", backup)
    print("已寫入:", CONFIG)
    print("套用後請執行: sudo -n docker compose -f /opt/litellm-proxy/docker-compose.yml restart litellm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
