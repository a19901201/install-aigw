#!/usr/bin/env python3
# 2026-12-16 異動：把 chatgpt/gpt-6.3-astra 的單價由 0 改為「牌價 × 折扣係數」估算，
# 讓成員每日 max_budget 對訂閱模型也生效（ChatGPT Pro 訂閱用量不等於免費，
# 以 OpenAI API 牌價乘 DISCOUNT 當作等值計費價）。
#   - 牌價取自 litellm.model_cost['gpt-6.3-astra']（2026-12-16 檢視值）
#   - 272k 長上下文分段價、快取讀寫價同步打折
#   - 只改既有 litellm_params 區塊，保留其餘設定；先 --dry-run 預覽，正式執行自動備份
import re
import shutil
import sys
import time

CONFIG = "/opt/litellm-proxy/config.yaml"

MODEL = "chatgpt/gpt-6.3-astra"

# 折算係數：牌價 × 0.2（2 折）。調整價格只需要改這一個數字。
DISCOUNT = 0.2

# OpenAI API 牌價（美元／token）
LIST_PRICES = [
    ("input_cost_per_token", 8e-6),
    ("output_cost_per_token", 40e-6),
    ("input_cost_per_token_above_272k_tokens", 16e-6),
    ("output_cost_per_token_above_272k_tokens", 60e-6),
    ("cache_read_input_token_cost", 4e-7),
    ("cache_creation_input_token_cost", 1e-5),
]

INDENT = "      "  # litellm_params 子欄位縮排（6 空白）


def num(x: float) -> str:
    return ("%.10f" % x).rstrip("0").rstrip(".")


COST_ITEMS = [(key, num(price * DISCOUNT)) for key, price in LIST_PRICES]


def mask(line):
    line = re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r'(database_url:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r"(master_key:\s*)\S+", r"\1***MASKED***", line)
    return line


def find_block(lines):
    start = None
    for i, line in enumerate(lines):
        if line.strip() == '- model_name: "%s"' % MODEL:
            start = i
            break
    if start is None:
        return None, None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("  - ") or (lines[i].strip() and not lines[i].startswith(" ")):
            end = i
            break
    return start, end


def patch_pricing(lines, dry_run):
    start, end = find_block(lines)
    if start is None:
        print("  ! 找不到 %s 的 model 區塊" % MODEL)
        return lines, False

    lp = None
    for i in range(start, end):
        if lines[i].strip() == "litellm_params:":
            lp = i
            break
    if lp is None:
        print("  ! %s 區塊內找不到 litellm_params" % MODEL)
        return lines, False

    lp_end = end
    for i in range(lp + 1, end):
        if lines[i].strip() and not lines[i].startswith(INDENT):
            lp_end = i
            break

    changed = False
    insert_at = lp_end
    for key, value in COST_ITEMS:
        pattern = re.compile(r"^%s%s:\s*\S+\s*$" % (re.escape(INDENT), re.escape(key)))
        found = None
        for i in range(lp + 1, lp_end):
            if pattern.match(lines[i]):
                found = i
                break
        desired = "%s%s: %s" % (INDENT, key, value)
        if found is not None:
            if lines[found] != desired:
                if dry_run:
                    print("  ~ %s: %s -> %s" % (key, lines[found].split(":", 1)[1].strip(), value))
                lines[found] = desired
                changed = True
            continue
        if dry_run:
            print("  + %s: %s" % (key, value))
        lines.insert(insert_at, desired)
        lp_end += 1
        insert_at += 1
        changed = True

    if not changed:
        print("  = 單價設定已符合（略過）")
    return lines, changed


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("折扣係數 DISCOUNT = %s（牌價 %s 折）" % (DISCOUNT, DISCOUNT * 10))
    print("\n=== %s 單價調整 ===" % MODEL)
    lines, changed = patch_pricing(lines, dry_run)

    if not changed:
        print("\n沒有任何變更。")
        return 0

    if dry_run:
        print("\n--- 變更後 model 區塊預覽（機密遮罩）---")
        start, end = find_block(lines)
        for line in lines[start:end]:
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
