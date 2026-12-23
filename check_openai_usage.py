#!/usr/bin/env python3
# 唯讀查詢 openai/gpt-6.3-astra（OpenAI 官方 API 直連）本月用量與上限百分比。
# 資料來源：LiteLLM 資料庫 LiteLLM_SpendLogs（docker exec litellm-db psql）。
#   - 計價為 config.yaml 設定的 100% OpenAI 牌價，與 OpenAI 實際計費同一公式
#     （誤差僅來自快取讀寫價與 >272k 分段價，已一併設定）。
#   - 註：OpenAI 官方帳單 API（GET /v1/organization/costs）需 Admin key（sk-admin-…、
#     scope api.usage.read）；目前 /opt/litellm-proxy/.openai_key 是 sk-proj- 專案金鑰，
#     呼叫會回 403 missing scopes: api.usage.read，故本腳本改由閘道 DB 統計本月用量。
#   - 只執行 SELECT，不寫入任何資料；不輸出任何金鑰內容。
#
# 用法：
#   sudo python3 check_openai_usage.py                   # 人類可讀輸出（台北時間）
#   sudo python3 check_openai_usage.py --json            # 輸出單行 JSON
#   sudo python3 check_openai_usage.py --limit 200       # 本次以 200 USD 當本月上限（不寫檔）
#   sudo python3 check_openai_usage.py --set-limit 200   # 寫入上限設定檔後結束
#   sudo python3 check_openai_usage.py --set-limit off   # 清除上限設定檔
#
# 上限來源優先序：--limit > 環境變數 OPENAI_MONTHLY_BUDGET > 設定檔 .openai_monthly_budget。
# 三者皆無時不顯示百分比，只顯示本月已用金額。
#
# 退出碼：0 成功；1 一般錯誤；4 資料庫或連線失敗
import calendar
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

MODEL = "openai/gpt-6.3-astra"
DB_CONTAINER = "litellm-db"
DB_USER = "litellm"
DB_NAME = "litellm"
LIMIT_FILE = "/opt/litellm-proxy/.openai_monthly_budget"
ENV_LIMIT = "OPENAI_MONTHLY_BUDGET"
HTTP_TIMEOUT = 30
TAIPEI = timezone(timedelta(hours=8))

MONTH_START_SQL = "date_trunc('month', now() AT TIME ZONE 'Asia/Taipei') AT TIME ZONE 'Asia/Taipei'"
MONTH_END_SQL = "(%s + interval '1 month')" % MONTH_START_SQL
DAY_START_SQL = "date_trunc('day', now() AT TIME ZONE 'Asia/Taipei') AT TIME ZONE 'Asia/Taipei'"


def parse_argv(argv):
    opts = {"as_json": False, "limit": None, "set_limit": None}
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
        else:
            raise SystemExit("錯誤：未知參數 %s" % arg)
        i += 1
    return opts


def to_float(raw):
    if raw is None or str(raw).strip() == "":
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if val > 0 else None


def read_limit(opts):
    val = to_float(opts.get("limit"))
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
        print("DB_ERROR: 找不到 docker 指令（請以 sudo 執行本腳本）", file=sys.stderr)
        raise SystemExit(4)
    except subprocess.TimeoutExpired:
        print("DB_ERROR: psql 查詢逾時（%ds）" % HTTP_TIMEOUT, file=sys.stderr)
        raise SystemExit(4)
    if proc.returncode != 0:
        print("DB_ERROR: psql 失敗 rc=%d %s" % (proc.returncode, proc.stderr.strip()[:300]), file=sys.stderr)
        raise SystemExit(4)
    return proc.stdout.strip()


def to_number(raw, cast=float, default=0):
    try:
        return cast(str(raw).strip())
    except (TypeError, ValueError):
        return default


def fetch_summary():
    sql = (
        'SELECT count(*), coalesce(sum(spend),0), coalesce(sum(total_tokens),0), '
        'coalesce(sum(prompt_tokens),0), coalesce(sum(completion_tokens),0), '
        "coalesce(max(\"startTime\")::text, '') "
        'FROM "LiteLLM_SpendLogs" '
        "WHERE model = '%s' AND \"startTime\" >= %s AND \"startTime\" < %s" % (MODEL, MONTH_START_SQL, MONTH_END_SQL)
    )
    line = run_query(sql)
    cols = (line.split("|") + [""] * 6)[:6]
    today_sql = (
        'SELECT count(*), coalesce(sum(spend),0) FROM "LiteLLM_SpendLogs" '
        "WHERE model = '%s' AND \"startTime\" >= %s" % (MODEL, DAY_START_SQL)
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


def fmt_usd(val):
    if val is None:
        return "(無)"
    if abs(val) >= 1:
        return "$%.2f" % val
    if abs(val) >= 0.01:
        return "$%.4f" % val
    return "$%.6f" % val


def main() -> int:
    opts = parse_argv(sys.argv[1:])
    if opts["set_limit"] is not None:
        return apply_set_limit(opts["set_limit"])

    now = datetime.now(TAIPEI)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    days_elapsed = now.day
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_end = month_start + timedelta(days=days_in_month)

    summary = fetch_summary()
    last_call = parse_utc(summary["last_call_utc"])
    limit, limit_source = read_limit(opts)

    used_percent = None
    remaining_usd = None
    if limit is not None:
        used_percent = round(summary["spend"] / limit * 100.0, 4)
        remaining_usd = round(max(0.0, limit - summary["spend"]), 6)
    daily_avg = summary["spend"] / days_elapsed if days_elapsed else summary["spend"]
    projected = daily_avg * days_in_month

    result = {
        "model": MODEL,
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

    if opts["as_json"]:
        print(json.dumps(result, ensure_ascii=False))
        return 0

    print("查詢時間：%s（台北）" % now.strftime("%Y-%m-%d %H:%M:%S"))
    print("模型：%s" % MODEL)
    print("統計區間：%s ~ %s（台北）" % (
        month_start.strftime("%Y-%m-%d %H:%M"), month_end.strftime("%Y-%m-%d %H:%M")))
    print("本月已用：%s（%d 次呼叫，%d tokens；prompt %d／completion %d）" % (
        fmt_usd(summary["spend"]), summary["calls"], summary["total_tokens"],
        summary["prompt_tokens"], summary["completion_tokens"]))
    print("今日已用：%s（%d 次呼叫）" % (fmt_usd(summary["today_spend"]), summary["today_calls"]))
    if limit is not None:
        print("本月上限：%s（來源：%s）" % (fmt_usd(limit), limit_source))
        print("已達上限：%.4f%%（剩餘 %s）" % (used_percent, fmt_usd(remaining_usd)))
    else:
        print("本月上限：未設定（可用 --set-limit 200 或 --limit 200 指定，%s 不存在）" % LIMIT_FILE)
    print("進度估算：已過 %d／%d 天，日均 %s，月底推估 %s" % (
        days_elapsed, days_in_month, fmt_usd(daily_avg), fmt_usd(projected)))
    print("最後一次呼叫：%s（台北）" % (
        last_call.strftime("%Y-%m-%d %H:%M:%S") if last_call else "(無)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
