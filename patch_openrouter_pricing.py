#!/usr/bin/env python3
# 2026-12-16 異動：從 OpenRouter 公開清單（https://openrouter.ai/api/v1/models）
# 補齊各 OpenRouter 具名模型的靜態計價欄位到 litellm_params，使 /v1/model/info
# 能回傳 input_cost_per_token / output_cost_per_token（供入口網與 Model Hub 顯示估算費率）。
#   - 涵蓋：z-ai/glm-5.3、z-ai/glm-5.3-flash、deepseek/deepseek-v4.1-flash-1214、
#     deepseek/deepseek-v4.1-flash-1017、google/gemini-4-hydrogen、anthropic/claude-sonnet-5.5
#   - 略過：baai/bge-m3（已有 embedding 單價）、chatgpt/gpt-6.3-astra（已有 2 折計價）
#   - 先 --dry-run 預覽（機密遮罩），正式執行自動備份 config.yaml.bak.<timestamp>。
import json
import re
import shutil
import sys
import time
import urllib.request

CONFIG = "/opt/litellm-proxy/config.yaml"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
INDENT = "      "

TARGET_MODELS = [
    ("z-ai/glm-5.3", "z-ai/glm-5.3"),
    ("z-ai/glm-5.3-flash", "z-ai/glm-5.3-flash"),
    ("deepseek/deepseek-v4.1-flash-1214", "deepseek/deepseek-v4.1-flash-1214"),
    ("deepseek/deepseek-v4.1-flash-1017", "deepseek/deepseek-v4.1-flash-1017"),
    ("google/gemini-4-hydrogen", "google/gemini-4-hydrogen"),
    ("anthropic/claude-sonnet-5.5", "anthropic/claude-sonnet-5.5"),
]

# 部分模型在 config.yaml 已鎖定特定 provider tag（例如僅走 flex 半價通道），
# 主清單 /api/v1/models 回傳的是一般牌價；改抓 /models/{id}/endpoints 取該 tag 實際單價。
ENDPOINT_TAG_OVERRIDES = {
    "google/gemini-4-hydrogen": "google-ai-studio/flex",
}

FIELD_MAP = [
    ("prompt", "input_cost_per_token"),
    ("completion", "output_cost_per_token"),
    ("input_cache_read", "cache_read_input_token_cost"),
    ("input_cache_write", "cache_creation_input_token_cost"),
]


def fmt_num(raw) -> str:
    val = float(raw)
    if val <= 0:
        return "0"
    return ("%.16f" % val).rstrip("0").rstrip(".")


def fetch_openrouter_pricing() -> dict:
    req = urllib.request.Request(
        OPENROUTER_MODELS_URL,
        headers={"User-Agent": "install-aigw/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    return {m["id"]: m.get("pricing") or {} for m in payload.get("data", []) if "id" in m}


def fetch_endpoint_pricing(model_id, tag):
    url = "%s/%s/endpoints" % (OPENROUTER_MODELS_URL, model_id)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "install-aigw/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    data = payload.get("data", payload) or {}
    for ep in data.get("endpoints", []):
        if ep.get("tag") == tag and (ep.get("pricing") or {}):
            return ep.get("pricing")
    return None


def mask(line):
    line = re.sub(r'(api_key:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r'(database_url:\s*")[^"]+', r"\1***MASKED***", line)
    line = re.sub(r"(master_key:\s*)\S+", r"\1***MASKED***", line)
    return line


def find_block(lines, model):
    start = None
    for i, line in enumerate(lines):
        if line.strip() == '- model_name: "%s"' % model:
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



def patch_model_pricing(lines, model, pricing, dry_run):
    start, end = find_block(lines, model)
    if start is None:
        print("  ! 找不到 %s 的 model 區塊（略過）" % model)
        return lines, False

    lp = None
    for i in range(start, end):
        if lines[i].strip() == "litellm_params:":
            lp = i
            break
    if lp is None:
        print("  ! %s 區塊找不到 litellm_params（略過）" % model)
        return lines, False

    lp_end = end
    for i in range(lp + 1, end):
        if lines[i].strip() and not lines[i].startswith(INDENT):
            lp_end = i
            break

    items = []
    for or_key, lt_key in FIELD_MAP:
        raw = pricing.get(or_key)
        if raw is None or raw == "":
            continue
        try:
            if float(raw) < 0:
                continue
        except (TypeError, ValueError):
            continue
        items.append((lt_key, fmt_num(raw)))

    if not items:
        print("  ! %s 在 OpenRouter pricing 無可用欄位（略過）" % model)
        return lines, False

    changed = False
    insert_at = lp_end
    for key, value in items:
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
        print("  = %s 計價已符合（略過）" % model)
    return lines, changed


def main() -> int:
    dry_run = "--dry-run" in sys.argv
    print("模式:", "DRY-RUN（不寫檔）" if dry_run else "寫入")
    print("抓取 OpenRouter 模型清單:", OPENROUTER_MODELS_URL)
    by_id = fetch_openrouter_pricing()
    print("取得模型數:", len(by_id))

    with open(CONFIG, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    any_changed = False
    for model, or_id in TARGET_MODELS:
        print("\n=== %s ===" % model)
        pricing = None
        tag = ENDPOINT_TAG_OVERRIDES.get(model)
        if tag:
            pricing = fetch_endpoint_pricing(or_id, tag)
            if pricing:
                print("  採用 endpoint tag: %s" % tag)
            else:
                print("  ! 找不到 endpoint tag %s，改用主清單牌價" % tag)
        if not pricing:
            pricing = by_id.get(or_id)
        if not pricing:
            print("  ! OpenRouter 清單找不到 %s（略過）" % or_id)
            continue
        lines, changed = patch_model_pricing(lines, model, pricing, dry_run)
        if changed:
            any_changed = True

    if not any_changed:
        print("\n沒有任何變更。")
        return 0

    if dry_run:
        print("\n--- 變更後 model_list 預覽（機密遮罩）---")
        for line in lines:
            if line.startswith("router_settings:") or line.startswith("general_settings:"):
                break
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
