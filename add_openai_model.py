#!/usr/bin/env python3
# 新增 openai/gpt-6.3-astra（OpenAI 官方 API 直連，與訂閱版 chatgpt/gpt-6.3-astra 獨立並存）
#   - api_key 讀自 /opt/litellm-proxy/.openai_key（權限 600 root）
#   - 單價採 API 牌價 100% 實扣（不打折；牌價來源見 patch_chatgpt_pricing.py）
#   - model_info 補 mode: responses、supports_vision、tokens 上限
#   - 不修改 router_settings（不設 fallback，避免其他成員在訂閱額度耗盡時誤燒 API 費用）
# 用法：先 --dry-run 預覽（機密遮罩），正式執行自動備份 config.yaml.bak.<timestamp>。
import os
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"
KEY_FILE = "/opt/litellm-proxy/.openai_key"

MODEL = "openai/gpt-6.3-astra"


def read_api_key():
    if not os.path.exists(KEY_FILE):
        raise SystemExit("錯誤：找不到金鑰檔案 %s" % KEY_FILE)
    with open(KEY_FILE, "r", encoding="utf-8") as fh:
        key = fh.read().strip()
    if not key:
        raise SystemExit("錯誤：金鑰檔案內容為空 %s" % KEY_FILE)
    return key


def build_model_block(api_key):
    return [
        "  # openai/gpt-6.3-astra：OpenAI 官方 API 直連（與訂閱版獨立並存，無 fallback，100% 牌價計費）",
        '  - model_name: "%s"' % MODEL,
        "    litellm_params:",
        '      model: "%s"' % MODEL,
        '      api_key: "%s"' % api_key,
        "      input_cost_per_token: 0.000008",
        "      output_cost_per_token: 0.00004",
        "      input_cost_per_token_above_272k_tokens: 0.000016",
        "      output_cost_per_token_above_272k_tokens: 0.00006",
        "      cache_read_input_token_cost: 0.0000004",
        "      cache_creation_input_token_cost: 0.00001",
        "    model_info:",
        "      mode: responses",
        "      supports_vision: true",
        "      max_input_tokens: 922000",
        "      max_output_tokens: 128000",
    ]


def mask(line):
    line = re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r'(database_url:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r"(master_key:\s*)\S+", r"\1***MASKED***", line)
    return line


def add_model_block(lines, api_key, dry_run):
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

    block = [""] + build_model_block(api_key)
    lines[insert_at:insert_at] = block
    if dry_run:
        for line in block:
            if line:
                print("  + %s" % mask(line).strip())
    return lines, True


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    api_key = read_api_key()
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("金鑰來源: %s (%d bytes)" % (KEY_FILE, len(api_key)))
    print("\n=== 新增 %s 具名模型 ===" % MODEL)
    lines, changed = add_model_block(lines, api_key, dry_run)

    if not changed:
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
