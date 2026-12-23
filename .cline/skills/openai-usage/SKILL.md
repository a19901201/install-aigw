---
name: openai-usage
description: 查詢 aigw 閘道 openai/gpt-6.3-astra（OpenAI API 直連）本月已用金額、呼叫數與上限百分比（唯讀）。當使用者問「OpenAI 用量」「API key 本月花了多少」「openai/gpt-6.3-astra 用了多少」「OpenAI 月度上限」「API 額度還剩多少」時使用。
---

# OpenAI API 本月用量查詢（openai-usage）

## 用途與範圍

- 查詢 `openai/gpt-6.3-astra` 本月（台北時間月初起）累計花費、呼叫數、tokens、今日用量與月底推估。
- 資料來源：主機 `aigw.shutokou.cc` 上的唯讀腳本 `/opt/litellm-proxy/check_openai_usage.py`，直接向 LiteLLM 資料庫 `LiteLLM_SpendLogs` 執行 SELECT（`docker exec litellm-db psql`）。
- 僅適用於 `install-aigw` 專案。

## 唯讀紅線

- 腳本只執行 SELECT，不寫入任何資料、不改動 config 或 DB。
- 不輸出任何金鑰內容；`/opt/litellm-proxy/.openai_key` 僅在腳本外（部署時）使用，本查詢腳本不讀取它。
- OpenAI 官方帳單 API（`/v1/organization/costs`）需 Admin key（`sk-admin-…`、scope `api.usage.read`），現有 `.openai_key` 為 `sk-proj-` 專案金鑰會回 403，因此不使用；金額以閘道 100% 牌價統計，與 OpenAI 計費同公式。

## 執行方式（擇一）

1. 透過本機 hub 呼叫（預設，PowerShell）：

```powershell
$script = 'sudo -n python3 /opt/litellm-proxy/check_openai_usage.py'
$body = @{ tool='run_script'; args=@{ project='install-aigw'; sudo=$true; interpreter='bash'; timeout_s=30; script=$script } } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/call' -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 5
```

輸出在回應的 `.result` 欄位。

2. SSH 登入主機後執行：`sudo python3 /opt/litellm-proxy/check_openai_usage.py`
3. 需要機器可讀時加 `--json`（單行 JSON）。

## 本月上限（百分比依據）

- 優先序：`--limit <USD>` > 環境變數 `OPENAI_MONTHLY_BUDGET` > 設定檔 `/opt/litellm-proxy/.openai_monthly_budget`。
- 三者皆無時只顯示本月已用金額，不顯示百分比。
- 設定／清除上限：`sudo python3 /opt/litellm-proxy/check_openai_usage.py --set-limit 200`（`--set-limit off` 清除）。

## 輸出判讀

- 人類可讀輸出包含：查詢時間（台北）、統計區間、本月已用金額與呼叫數／tokens（prompt／completion）、今日已用、本月上限與已達百分比（有設定時）、已過天數與日均、月底推估、最後一次呼叫時間。
- 整理給使用者時重點回報：本月已用金額、是否有設定上限與已達百分比、月底推估。

## 退出碼與處理

- `0`：成功，回報查詢結果。
- `1`：一般錯誤（參數錯誤或設定檔寫入失敗）。
- `4`：資料庫或連線失敗（多半是未以 sudo 執行或 `litellm-db` 容器未啟動），回報錯誤訊息，最多重試一次，仍失敗不臆測。

## 主機上沒有此腳本時（首次部署）

- 唯一來源是 repo 根目錄 `check_openai_usage.py`，不要重新撰寫。
- 用 hub 的 `upload_file` 上傳到 `/tmp`，再執行 `sudo install -m 750 -o root -g root /tmp/check_openai_usage.py /opt/litellm-proxy/check_openai_usage.py` 並刪除 `/tmp` 暫存檔。

## 修改腳本時

- 改 repo 根目錄 `check_openai_usage.py` → 本機 `python -m py_compile` → 上傳覆蓋主機版本（維持 750 root:root）→ 在主機實測一次人類可讀與 `--json` → 更新 README 並提交 git。
