#!/usr/bin/env python3
# 手動清空成員金鑰當日已用額度（spend），可附帶調整 max_budget。
# 透過 LiteLLM 管理 API 操作，會同時清除 spend 計數器與快取，避免閘道沿用舊值：
#   - POST /key/{token}/reset_spend  {"reset_to": 0.0}   （管理員專用，reset_to 需 <= max_budget）
#   - POST /key/update              {"key_alias": ..., "max_budget": ...}
# 全程只印摘要，絕不輸出 key／token／密鑰內容。
#
# 用法：
#   sudo python3 reset_key_spend.py                     # 清空所有成員金鑰的 spend
#   sudo python3 reset_key_spend.py JR KZ Shor          # 只清空指定別名
#   sudo python3 reset_key_spend.py --set-budget Shor=50   # 同時把 Shor 的 max_budget 改為 50
#   sudo python3 reset_key_spend.py --dry-run           # 只顯示計畫，不送出請求
import json
import os
import subprocess
import sys
import urllib.request

MK_FILE = "/tmp/mk.txt"
PROXY = "http://127.0.0.1:4000"
LIST_URL = PROXY + "/key/list?return_full_object=true&page_size=100"
HTTP_TIMEOUT = 30


def get_master_key() -> str:
    """依序取得主密鑰：環境變數 AIGW_MASTER_KEY → /tmp/mk.txt → 容器環境 LITELLM_MASTER_KEY。
    全程不輸出密鑰內容。"""
    mk = os.environ.get("AIGW_MASTER_KEY", "").strip()
    if mk:
        return mk
    if os.path.exists(MK_FILE):
        mk = open(MK_FILE).read().strip()
        if mk:
            return mk
    try:
        out = subprocess.run(
            ["docker", "exec", "litellm-proxy", "printenv", "LITELLM_MASTER_KEY"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        mk = out.stdout.strip()
        if mk:
            return mk
    except Exception:
        pass
    raise SystemExit("找不到主密鑰（AIGW_MASTER_KEY／/tmp/mk.txt／容器環境 LITELLM_MASTER_KEY 皆無）")


def call(mk, url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Authorization": "Bearer " + mk}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        return json.load(resp)


def list_keys(mk):
    out = call(mk, LIST_URL)
    keys = out.get("keys") if isinstance(out, dict) else out
    return keys or []


def parse_argv(argv):
    dry_run = "--dry-run" in argv
    set_budget = {}
    aliases = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--dry-run":
            i += 1
            continue
        if arg == "--set-budget":
            if i + 1 >= len(argv):
                raise SystemExit("錯誤：--set-budget 需要 ALIAS=AMOUNT")
            raw = argv[i + 1]
            if "=" not in raw:
                raise SystemExit("錯誤：--set-budget 格式為 ALIAS=AMOUNT")
            alias, amount = raw.split("=", 1)
            try:
                set_budget[alias] = float(amount)
            except ValueError:
                raise SystemExit("錯誤：--set-budget 金額必須是數字")
            i += 2
            continue
        aliases.append(arg)
        i += 1
    return dry_run, set_budget, aliases


def main() -> int:
    dry_run, set_budget, aliases = parse_argv(sys.argv[1:])
    mk = get_master_key()
    keys = list_keys(mk)

    by_alias = {}
    for key in keys:
        alias = key.get("key_alias")
        if alias:
            by_alias[alias] = key

    targets = aliases or [a for a in by_alias if by_alias[a].get("budget_duration")]
    ok = True

    for alias in sorted(set(targets) | set(set_budget)):
        key = by_alias.get(alias)
        if key is None:
            print("SKIP（找不到別名）:", alias)
            ok = False
            continue
        token = key.get("token")
        spend = key.get("spend")
        budget = key.get("max_budget")
        reset_at = key.get("budget_reset_at")
        new_budget = set_budget.get(alias)

        plan = "spend %s -> 0" % spend
        if new_budget is not None:
            plan += " | max_budget %s -> %s" % (budget, new_budget)
        print(("PLAN " if dry_run else "RUN  ") + alias + " | " + plan + " | reset_at=" + str(reset_at))

        if dry_run:
            continue

        try:
            if new_budget is not None:
                call(mk, PROXY + "/key/update", {"key_alias": alias, "max_budget": new_budget})
            if token:
                call(mk, PROXY + "/key/" + token + "/reset_spend", {"reset_to": 0.0})
            else:
                print("FAIL", alias, "缺少 token，無法呼叫 reset_spend")
                ok = False
        except Exception as exc:
            ok = False
            detail = ""
            if hasattr(exc, "read"):
                try:
                    detail = exc.read().decode()
                except Exception:
                    detail = ""
            print("FAIL", alias, exc, detail[:300])

    if dry_run:
        print("DRY-RUN 完成，未送出任何請求。")
        return 0

    print("=== 事後狀態 ===")
    for key in list_keys(mk):
        print(
            "alias=%s | max_budget=%s | dur=%s | spend=%s | reset_at=%s"
            % (
                key.get("key_alias"),
                key.get("max_budget"),
                key.get("budget_duration"),
                key.get("spend"),
                key.get("budget_reset_at"),
            )
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
