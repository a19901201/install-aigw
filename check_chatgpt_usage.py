#!/usr/bin/env python3
# 唯讀查詢 ChatGPT Pro 訂閱的週用量（已用百分比與重置時間）。
# 資料來源：GET https://chatgpt.com/backend-api/wham/usage（與 Codex 客戶端同一端點）。
#
# 唯讀保證（確保不會讓閘道手上的 OAuth 權杖失效）：
#   - 只讀取 acct1.json 的 access_token、account_id、expires_at。
#   - 絕不讀取或使用 refresh_token，不換發權杖、不寫入任何檔案。
#   - refresh_token 的單一寫入者永遠是 litellm-proxy，外部工具不得並行換發。
#   - 回應中的 email、user_id、account_id 一律不輸出。
#   - access_token 過期或 API 回 401/403 時只提示處理方式，不在本腳本內重試或 refresh。
#
# 用法：
#   sudo python3 check_chatgpt_usage.py                       # 人類可讀輸出（台北時間）
#   sudo python3 check_chatgpt_usage.py --json                # 輸出單行 JSON
#   python3 check_chatgpt_usage.py --auth-file <路徑>         # 指定憑證檔（測試用）
#
# 退出碼：0 成功；1 一般錯誤；2 權杖已過期；3 未授權（401/403）；4 連線或解析失敗
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

AUTH_FILE = "/opt/litellm-proxy/data/chatgpt-auth/acct1.json"
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
HTTP_TIMEOUT = 20
EXPIRY_SKEW_SECONDS = 60
TAIPEI = timezone(timedelta(hours=8))


def taipei_dt(ts):
    if ts is None:
        return None
    try:
        from zoneinfo import ZoneInfo

        return datetime.fromtimestamp(float(ts), ZoneInfo("Asia/Taipei"))
    except Exception:
        return datetime.fromtimestamp(float(ts), TAIPEI)


def fmt_time(ts):
    dt = taipei_dt(ts)
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else "(無)"


def fmt_duration(seconds):
    seconds = int(max(0, float(seconds)))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append("%d 天" % days)
    if hours:
        parts.append("%d 小時" % hours)
    if minutes and not days:
        parts.append("%d 分" % minutes)
    return " ".join(parts) or "不到 1 分"


def fmt_window(seconds):
    if not seconds:
        return "(未提供)"
    seconds = int(seconds)
    if seconds % 604800 == 0:
        return "%d 週" % (seconds // 604800)
    if seconds % 86400 == 0:
        return "%d 天" % (seconds // 86400)
    if seconds % 3600 == 0:
        return "%d 小時" % (seconds // 3600)
    return "%d 秒" % seconds


def parse_argv(argv):
    as_json = "--json" in argv
    auth_file = AUTH_FILE
    if "--auth-file" in argv:
        pos = argv.index("--auth-file")
        if pos + 1 >= len(argv):
            raise SystemExit("錯誤：--auth-file 需要一個檔案路徑")
        auth_file = argv[pos + 1]
    return as_json, auth_file


def load_auth(auth_file):
    if not os.path.exists(auth_file):
        print("ERROR: 找不到憑證檔: %s" % auth_file, file=sys.stderr)
        return None
    try:
        with open(auth_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        print("ERROR: 憑證檔無法解析: %s" % exc, file=sys.stderr)
        return None
    if not data.get("access_token"):
        print("ERROR: 憑證檔缺少 access_token", file=sys.stderr)
        return None
    return data


def build_window(raw):
    if not isinstance(raw, dict):
        return None
    reset_at = raw.get("reset_at")
    used = raw.get("used_percent")
    remaining_seconds = raw.get("reset_after_seconds")
    if remaining_seconds is None and reset_at is not None:
        remaining_seconds = max(0, float(reset_at) - time.time())
    return {
        "used_percent": used,
        "remaining_percent": (round(100 - float(used), 2) if used is not None else None),
        "limit_window_seconds": raw.get("limit_window_seconds"),
        "reset_at": reset_at,
        "reset_at_taipei": taipei_dt(reset_at).isoformat() if reset_at else None,
        "reset_after_seconds": int(remaining_seconds) if remaining_seconds is not None else None,
    }
def fetch_usage(auth):
    req = urllib.request.Request(
        USAGE_URL,
        headers={
            "Authorization": "Bearer " + auth["access_token"],
            "ChatGPT-Account-Id": auth.get("account_id") or "",
            "User-Agent": "codex-cli/0.0.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def main() -> int:
    as_json, auth_file = parse_argv(sys.argv[1:])
    auth = load_auth(auth_file)
    if auth is None:
        return 1

    now = time.time()
    expires_at = auth.get("expires_at")
    if expires_at is not None and now >= float(expires_at) - EXPIRY_SKEW_SECONDS:
        print(
            "TOKEN_EXPIRED: access_token 已過期（%s），本腳本不自行換發。\n"
            "請先送一筆極小請求給 chatgpt/gpt-6.3-astra（由 litellm-proxy 安全換發並寫回），再重跑本腳本。"
            % fmt_time(expires_at),
            file=sys.stderr,
        )
        return 2

    try:
        data = fetch_usage(auth)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            print(
                "UNAUTHORIZED: ChatGPT usage API 回 HTTP %d；本腳本不自行換發。\n"
                "請先送一筆極小請求給 chatgpt/gpt-6.3-astra 讓 litellm-proxy 換發權杖後再試。" % exc.code,
                file=sys.stderr,
            )
            return 3
        print("HTTP_ERROR: HTTP %d %s" % (exc.code, exc.reason), file=sys.stderr)
        return 4
    except Exception as exc:
        print("REQUEST_FAILED: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 4

    rate_limit = data.get("rate_limit") or {}
    primary = build_window(rate_limit.get("primary_window"))
    secondary = build_window(rate_limit.get("secondary_window"))
    model_usage = {
        name: bool((info or {}).get("available"))
        for name, info in (data.get("model_usage") or {}).items()
    }

    result = {
        "checked_at": int(now),
        "checked_at_taipei": taipei_dt(now).isoformat(),
        "plan_type": data.get("plan_type"),
        "allowed": rate_limit.get("allowed"),
        "limit_reached": rate_limit.get("limit_reached"),
        "primary_window": primary,
        "secondary_window": secondary,
        "model_usage": model_usage,
        "token_expires_at": int(expires_at) if expires_at is not None else None,
        "token_expires_at_taipei": taipei_dt(expires_at).isoformat() if expires_at is not None else None,
    }

    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return 0

    print("查詢時間：%s（台北）" % fmt_time(now))
    print("方案：%s" % (result["plan_type"] or "(未知)"))
    print("狀態：allowed=%s limit_reached=%s" % (result["allowed"], result["limit_reached"]))
    if primary:
        print("主視窗額度：已用 %s%%（剩餘 %s%%）｜視窗長度 %s" % (
            primary["used_percent"], primary["remaining_percent"], fmt_window(primary["limit_window_seconds"])))
        print("重置時間：%s（台北）｜距今 %s" % (
            fmt_time(primary["reset_at"]), fmt_duration(primary["reset_after_seconds"] or 0)))
    else:
        print("主視窗額度：(API 未提供)")
    if secondary:
        print("次要視窗額度：已用 %s%%｜重置 %s（距今 %s）" % (
            secondary["used_percent"], fmt_time(secondary["reset_at"]), fmt_duration(secondary["reset_after_seconds"] or 0)))
    else:
        print("次要視窗額度：無（Pro 方案僅有週視窗）")
    if model_usage:
        print("模型可用性：" + "、".join("%s=%s" % (k, "可用" if v else "不可用") for k, v in model_usage.items()))
    print("access_token 到期：%s（台北）" % fmt_time(expires_at))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())