#!/usr/bin/env python3
# 唯讀用量查詢（整合腳本）：同一個程式處理兩個來源
#   chatgpt  訂閱型 chatgpt/gpt-6.3-astra（ChatGPT Pro）每週額度與重置時間
#            端點 GET https://chatgpt.com/backend-api/wham/usage（與 Codex 客戶端相同）
#   api      API 型 openai/gpt-6.3-astra（OpenAI 官方直連）本月用量與上限百分比
#            來源 LiteLLM DB LiteLLM_SpendLogs（docker exec litellm-db psql，僅 SELECT）
#   all      （預設）兩者都查
#
# 唯讀保證：
#   - chatgpt：只讀 acct1.json 的 access_token、account_id、expires_at；絕不讀 refresh_token、
#     不換發、不寫檔；email／user_id／account_id 一律不輸出。
#     LiteLLM 的 llms/chatgpt/authenticator.py 對 acct1.json 無跨進程鎖，外部若自行 refresh
#     會讓舊 token 立即作廢並迫使閘道重新登入，refresh 的唯一角色永遠是 litellm-proxy。
#   - api：只執行 SELECT，不寫入任何資料；不讀 .openai_key。
#     OpenAI 官方帳單 API（/v1/organization/costs）需 Admin key（sk-admin-…、scope
#     api.usage.read），現有 .openai_key 為 sk-proj- 專案金鑰實測回 403，故用閘道 DB 統計。
#
# 用法：
#   sudo python3 usage_openai.py                       # 兩者都查（人類可讀）
#   sudo python3 usage_openai.py chatgpt               # 只查訂閱週額度
#   sudo python3 usage_openai.py api                   # 只查 API 本月用量
#   sudo python3 usage_openai.py all --json            # 單行 JSON
#   sudo python3 usage_openai.py api --limit 200       # 本次指定本月上限，不寫檔
#   sudo python3 usage_openai.py api --set-limit 200   # 寫入上限設定檔（off 可清除）
#   sudo python3 usage_openai.py chatgpt --auth-file <路徑>   # 測試用
#
# 本月上限來源優先序：--limit > 環境變數 OPENAI_MONTHLY_BUDGET > 設定檔 .openai_monthly_budget
#   三者皆無時只顯示本月已用金額，不顯示百分比。
#
# 退出碼：0 成功；1 一般錯誤；2 權杖已過期（chatgpt）；3 未授權 401／403（chatgpt）；
#         4 連線／解析／DB 失敗
import calendar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8))

# ---- chatgpt（訂閱週額度）----
AUTH_FILE = "/opt/litellm-proxy/data/chatgpt-auth/acct1.json"
CHATGPT_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
EXPIRY_SKEW_SECONDS = 60

# ---- api（OpenAI API 本月用量）----
API_MODEL = "openai/gpt-6.3-astra"
DB_CONTAINER = "litellm-db"
DB_USER = "litellm"
DB_NAME = "litellm"
LIMIT_FILE = "/opt/litellm-proxy/.openai_monthly_budget"
ENV_LIMIT = "OPENAI_MONTHLY_BUDGET"
HTTP_TIMEOUT = 30

MONTH_START_SQL = "date_trunc('month', now() AT TIME ZONE 'Asia/Taipei') AT TIME ZONE 'Asia/Taipei'"
MONTH_END_SQL = "(%s + interval '1 month')" % MONTH_START_SQL
DAY_START_SQL = "date_trunc('day', now() AT TIME ZONE 'Asia/Taipei') AT TIME ZONE 'Asia/Taipei'"


def taipei_dt(ts):
    if ts is None:
        return None
    try:
        from zoneinfo import ZoneInfo

        return datetime.fromtimestamp(float(ts), ZoneInfo("Asia/Taipei"))
    except Exception:
        return datetime.fromtimestamp(float(ts), TAIPEI)


def fmt_ts(ts):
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


def fmt_usd(val):
    if val is None:
        return "(無)"
    if abs(val) >= 1:
        return "$%.2f" % val
    if abs(val) >= 0.01:
        return "$%.4f" % val
    return "$%.6f" % val


# ===================== chatgpt：訂閱週額度 =====================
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


def fetch_chatgpt_usage(auth):
    req = urllib.request.Request(
        CHATGPT_USAGE_URL,
        headers={
            "Authorization": "Bearer " + auth["access_token"],
            "ChatGPT-Account-Id": auth.get("account_id") or "",
            "User-Agent": "codex-cli/0.0.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def collect_chatgpt(auth_file):
    """回傳 (exit_code, result_dict_or_None, human_lines)。"""
    auth = load_auth(auth_file)
    if auth is None:
        return 1, None, []

    now = time.time()
    expires_at = auth.get("expires_at")
    if expires_at is not None and now >= float(expires_at) - EXPIRY_SKEW_SECONDS:
        print(
            "TOKEN_EXPIRED: access_token 已過期（%s），本腳本不自行換發。\n"
            "請先送一筆極小請求給 chatgpt/gpt-6.3-astra（由 litellm-proxy 安全換發並寫回），再重跑本腳本。"
            % fmt_ts(expires_at),
            file=sys.stderr,
        )
        return 2, None, []

    try:
        data = fetch_chatgpt_usage(auth)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            print(
                "UNAUTHORIZED: ChatGPT usage API 回 HTTP %d；本腳本不自行換發。\n"
                "請先送一筆極小請求給 chatgpt/gpt-6.3-astra 讓 litellm-proxy 換發權杖後再試。" % exc.code,
                file=sys.stderr,
            )
            return 3, None, []
        print("HTTP_ERROR: HTTP %d %s" % (exc.code, exc.reason), file=sys.stderr)
        return 4, None, []
    except Exception as exc:
        print("REQUEST_FAILED: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 4, None, []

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

    lines = [
        "查詢時間：%s（台北）" % fmt_ts(now),
        "方案：%s" % (result["plan_type"] or "(未知)"),
        "狀態：allowed=%s limit_reached=%s" % (result["allowed"], result["limit_reached"]),
    ]
    if primary:
        lines.append("主視窗額度：已用 %s%%（剩餘 %s%%）｜視窗長度 %s" % (
            primary["used_percent"], primary["remaining_percent"], fmt_window(primary["limit_window_seconds"])))
        lines.append("重置時間：%s（台北）｜距今 %s" % (
            fmt_ts(primary["reset_at"]), fmt_duration(primary["reset_after_seconds"] or 0)))
    else:
        lines.append("主視窗額度：(API 未提供)")
    if secondary:
        lines.append("次要視窗額度：已用 %s%%｜重置 %s（距今 %s）" % (
            secondary["used_percent"], fmt_ts(secondary["reset_at"]),
            fmt_duration(secondary["reset_after_seconds"] or 0)))
    else:
        lines.append("次要視窗額度：無（Pro 方案僅有週視窗）")
    if model_usage:
        lines.append("模型可用性：" + "、".join(
            "%s=%s" % (k, "可用" if v else "不可用") for k, v in model_usage.items()))
    lines.append("access_token 到期：%s（台北）" % fmt_ts(expires_at))
    return 0, result, lines


# ===================== api：OpenAI API 本月用量 =====================
def to_float(raw):
    if raw is None or str(raw).strip() == "":
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if val > 0 else None


def read_limit(limit_arg):
    val = to_float(limit_arg)
    if val is not None:
        return val, "--limit"
    val = to_float(os.environ.get(ENV_LIMIT))
    if val is not None:
        return val, "環境變數 %s" % ENV_LIMIT
    if os.path.exists(LIMIT_FILE):
        try:
            with open(LIMIT_FILE, "r", encoding="utf-8") as fh:
                val = to_float(fh.read().strip())
        except OSError:
            val = None
        if val is not None:
            return val, "設定檔 %s" % LIMIT_FILE
    return None, None


def apply_set_limit(raw):
    text = str(raw).strip()
    if text.lower() in ("off", "none", "0", "0.0"):
        if os.path.exists(LIMIT_FILE):
            os.remove(LIMIT_FILE)
            print("已清除上限設定：%s" % LIMIT_FILE)
        else:
            print("上限設定檔不存在：%s" % LIMIT_FILE)
        return 0
    val = to_float(text)
    if val is None:
        print("錯誤：--set-limit 需為大於 0 的數字或 off", file=sys.stderr)
        return 1
    with open(LIMIT_FILE, "w", encoding="utf-8") as fh:
        fh.write(("%g" % val) + "\n")
    try:
        os.chmod(LIMIT_FILE, 0o600)
    except OSError:
        pass
    print("已設定本月上限：$%.2f（%s）" % (val, LIMIT_FILE))
    return 0


def run_query(sql):
    cmd = [
        "docker", "exec", DB_CONTAINER, "psql",
        "-U", DB_USER, "-d", DB_NAME, "-A", "-t", "-F", "|", "-v", "ON_ERROR_STOP=1", "-c", sql,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=HTTP_TIMEOUT)
    except FileNotFoundError:
        raise RuntimeError("找不到 docker 指令（請以 sudo 執行本腳本）")
    except subprocess.TimeoutExpired:
        raise RuntimeError("psql 查詢逾時（%ds）" % HTTP_TIMEOUT)
    if proc.returncode != 0:
        raise RuntimeError("psql 失敗 rc=%d %s" % (proc.returncode, proc.stderr.strip()[:300]))
    return proc.stdout.strip()


def to_number(raw, cast=float, default=0):
    try:
        return cast(str(raw).strip())
    except (TypeError, ValueError):
        return default


def fetch_api_summary():
    sql = (
        'SELECT count(*), coalesce(sum(spend),0), coalesce(sum(total_tokens),0), '
        'coalesce(sum(prompt_tokens),0), coalesce(sum(completion_tokens),0), '
        "coalesce(max(\"startTime\")::text, '') "
        'FROM "LiteLLM_SpendLogs" '
        "WHERE model = '%s' AND \"startTime\" >= %s AND \"startTime\" < %s" % (API_MODEL, MONTH_START_SQL, MONTH_END_SQL)
    )
    line = run_query(sql)
    cols = (line.split("|") + [""] * 6)[:6]
    today_sql = (
        'SELECT count(*), coalesce(sum(spend),0) FROM "LiteLLM_SpendLogs" '
        "WHERE model = '%s' AND \"startTime\" >= %s" % (API_MODEL, DAY_START_SQL)
    )
    today_line = run_query(today_sql)
    tcols = (today_line.split("|") + [""] * 2)[:2]
    return {
        "calls": to_number(cols[0], int),
        "spend": to_number(cols[1], float),
        "total_tokens": to_number(cols[2], int),
        "prompt_tokens": to_number(cols[3], int),
        "completion_tokens": to_number(cols[4], int),
        "last_call_utc": cols[5] or None,
        "today_calls": to_number(tcols[0], int),
        "today_spend": to_number(tcols[1], float),
    }


def parse_utc(raw):
    if not raw:
        return None
    text = raw.strip().replace(" ", "T")
    if text.endswith("+00"):
        text = text[:-3] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TAIPEI)


def collect_api(limit_arg):
    """回傳 (exit_code, result_dict_or_None, human_lines)。"""
    try:
        summary = fetch_api_summary()
    except RuntimeError as exc:
        print("DB_ERROR: %s" % exc, file=sys.stderr)
        return 4, None, []

    now = datetime.now(TAIPEI)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    days_elapsed = now.day
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_end = month_start + timedelta(days=days_in_month)

    last_call = parse_utc(summary["last_call_utc"])
    limit, limit_source = read_limit(limit_arg)

    used_percent = None
    remaining_usd = None
    if limit is not None:
        used_percent = round(summary["spend"] / limit * 100.0, 4)
        remaining_usd = round(max(0.0, limit - summary["spend"]), 6)
    daily_avg = summary["spend"] / days_elapsed if days_elapsed else summary["spend"]
    projected = daily_avg * days_in_month

    result = {
        "model": API_MODEL,
        "checked_at_taipei": now.isoformat(timespec="seconds"),
        "month_start_taipei": month_start.isoformat(timespec="seconds"),
        "month_end_taipei": month_end.isoformat(timespec="seconds"),
        "month_spend_usd": round(summary["spend"], 6),
        "month_calls": summary["calls"],
        "month_total_tokens": summary["total_tokens"],
        "month_prompt_tokens": summary["prompt_tokens"],
        "month_completion_tokens": summary["completion_tokens"],
        "today_spend_usd": round(summary["today_spend"], 6),
        "today_calls": summary["today_calls"],
        "last_call_taipei": last_call.isoformat(timespec="seconds") if last_call else None,
        "monthly_limit_usd": limit,
        "limit_source": limit_source,
        "used_percent": used_percent,
        "remaining_usd": remaining_usd,
        "days_elapsed": days_elapsed,
        "days_in_month": days_in_month,
        "daily_avg_usd": round(daily_avg, 6),
        "projected_month_usd": round(projected, 6),
    }

    lines = [
        "查詢時間：%s（台北）" % now.strftime("%Y-%m-%d %H:%M:%S"),
        "模型：%s" % API_MODEL,
        "統計區間：%s ~ %s（台北）" % (
            month_start.strftime("%Y-%m-%d %H:%M"), month_end.strftime("%Y-%m-%d %H:%M")),
        "本月已用：%s（%d 次呼叫，%d tokens；prompt %d／completion %d）" % (
            fmt_usd(summary["spend"]), summary["calls"], summary["total_tokens"],
            summary["prompt_tokens"], summary["completion_tokens"]),
        "今日已用：%s（%d 次呼叫）" % (fmt_usd(summary["today_spend"]), summary["today_calls"]),
    ]
    if limit is not None:
        lines.append("本月上限：%s（來源：%s）" % (fmt_usd(limit), limit_source))
        lines.append("已達上限：%.4f%%（剩餘 %s）" % (used_percent, fmt_usd(remaining_usd)))
    else:
        lines.append("本月上限：未設定（可用 --set-limit 200 或 --limit 200 指定，%s 不存在）" % LIMIT_FILE)
    lines.append("進度估算：已過 %d／%d 天，日均 %s，月底推估 %s" % (
        days_elapsed, days_in_month, fmt_usd(daily_avg), fmt_usd(projected)))
    lines.append("最後一次呼叫：%s（台北）" % (
        last_call.strftime("%Y-%m-%d %H:%M:%S") if last_call else "(無)"))
    return 0, result, lines


# ===================== 參數解析與主程式 =====================
SCOPES = ("chatgpt", "api", "all")


def parse_argv(argv):
    opts = {"scope": "all", "as_json": False, "limit": None, "set_limit": None, "auth_file": AUTH_FILE}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--json":
            opts["as_json"] = True
        elif arg == "--limit":
            if i + 1 >= len(argv):
                raise SystemExit("錯誤：--limit 需要一個數字（USD）")
            opts["limit"] = argv[i + 1]
            i += 1
        elif arg == "--set-limit":
            if i + 1 >= len(argv):
                raise SystemExit("錯誤：--set-limit 需要一個數字（USD）或 off")
            opts["set_limit"] = argv[i + 1]
            i += 1
        elif arg == "--auth-file":
            if i + 1 >= len(argv):
                raise SystemExit("錯誤：--auth-file 需要一個檔案路徑")
            opts["auth_file"] = argv[i + 1]
            i += 1
        elif arg in SCOPES:
            opts["scope"] = arg
        else:
            raise SystemExit("錯誤：未知參數 %s（可用範圍：chatgpt｜api｜all）" % arg)
        i += 1
    return opts


def main() -> int:
    opts = parse_argv(sys.argv[1:])
    if opts["set_limit"] is not None:
        return apply_set_limit(opts["set_limit"])

    scope = opts["scope"]
    codes = []
    results = {}
    sections = []

    if scope in ("chatgpt", "all"):
        code, result, lines = collect_chatgpt(opts["auth_file"])
        codes.append(code)
        results["chatgpt"] = result
        sections.append(("=== ChatGPT 訂閱週額度（chatgpt/gpt-6.3-astra）===", code, lines))

    if scope in ("api", "all"):
        code, result, lines = collect_api(opts["limit"])
        codes.append(code)
        results["api"] = result
        sections.append(("=== OpenAI API 本月用量（openai/gpt-6.3-astra）===", code, lines))

    if opts["as_json"]:
        payload = results if scope == "all" else results.get(scope)
        print(json.dumps(payload, ensure_ascii=False))
        return next((c for c in codes if c != 0), 0)

    for idx, (title, code, lines) in enumerate(sections):
        if scope == "all":
            if idx:
                print("")
            print(title)
        if code == 0:
            for line in lines:
                print(line)
        else:
            print("(查詢失敗，退出碼 %d，詳見錯誤訊息)" % code)

    if scope == "all" and all(c == 0 for c in codes):
        return 0
    return next((c for c in codes if c != 0), 0)


if __name__ == "__main__":
    raise SystemExit(main())
