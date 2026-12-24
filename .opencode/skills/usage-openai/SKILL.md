---
name: usage-openai
description: 查詢 aigw 閘道的用量（唯讀）：ChatGPT Pro 訂閱 chatgpt/gpt-6.3-astra 的每週額度已用百分比與重置時間，以及 OpenAI API 直連 openai/gpt-6.3-astra 的本月已用金額、呼叫數與上限百分比。當使用者問「用量」「GPT 週額度」「ChatGPT 用量」「還剩多少額度」「什麼時候重置」「OpenAI 用量」「API key 本月花了多少」「OpenAI 月度上限」時使用。
---

# aigw 用量查詢（usage-openai）

## 用途與範圍

- 同一個腳本、兩個來源，僅適用於 `install-aigw` 專案，主機 `aigw.shutokou.cc`：
  - `chatgpt`：訂閱型 `chatgpt/gpt-6.3-astra`（ChatGPT Pro）每週額度與重置時間，來源 `GET https://chatgpt.com/backend-api/wham/usage`。
  - `api`：API 型 `openai/gpt-6.3-astra`（OpenAI 官方直連）本月用量與上限百分比，來源 LiteLLM DB `LiteLLM_SpendLogs`（`docker exec litellm-db psql`，僅 SELECT，台北時間月初切分，100% 牌價）。
  - `all`（預設）：兩者都查。
- 唯一腳本來源：repo 根目錄 `usage_openai.py`，主機位置 `/opt/litellm-proxy/usage_openai.py`（root:root、750）。

## 唯讀紅線

- `chatgpt`：只讀 `/opt/litellm-proxy/data/chatgpt-auth/acct1.json` 的 `access_token`、`account_id`、`expires_at`。**絕不讀取或使用 `refresh_token`，不自行換發權杖，不寫入 `acct1.json` 或任何檔案。** LiteLLM 對 `acct1.json` 無跨進程鎖，外部 refresh 會讓舊 token 立刻失效並迫使閘道重新登入；refresh 的唯一角色永遠是 `litellm-proxy`。
- 不得輸出 `email`、`user_id`、`account_id`、`access_token`、`refresh_token` 等任何內容。
- `api`：只執行 SELECT，不寫入 DB；不讀 `.openai_key`。OpenAI 官方帳單 API（`/v1/organization/costs`）需 Admin key（`sk-admin-…`、scope `api.usage.read`），現有 `.openai_key` 為 `sk-proj-` 專案金鑰會回 403，故不使用。

## 執行方式（擇一）

1. 透過本機 hub 呼叫（預設，PowerShell）：

```powershell
$script = 'sudo -n python3 /opt/litellm-proxy/usage_openai.py'
$body = @{ tool='run_script'; args=@{ project='install-aigw'; sudo=$true; interpreter='bash'; timeout_s=40; script=$script } } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/call' -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 5
```

輸出在回應的 `.result` 欄位。

2. SSH 登入主機後執行：

```bash
sudo python3 /opt/litellm-proxy/usage_openai.py                 # 兩者都查
sudo python3 /opt/litellm-proxy/usage_openai.py chatgpt         # 只查訂閱週額度
sudo python3 /opt/litellm-proxy/usage_openai.py api             # 只查 API 本月用量
sudo python3 /opt/litellm-proxy/usage_openai.py all --json      # 單行 JSON（{"chatgpt":…, "api":…}）
```

## 本月上限（API 百分比依據）

- 優先序：`--limit <USD>` > 環境變數 `OPENAI_MONTHLY_BUDGET` > 設定檔 `/opt/litellm-proxy/.openai_monthly_budget`。
- 三者皆無時只顯示本月已用金額，不顯示百分比。
- 設定／清除：`sudo python3 /opt/litellm-proxy/usage_openai.py api --set-limit 200`（`--set-limit off` 清除）。

## 輸出判讀

- `chatgpt` 段：方案、`allowed`／`limit_reached`、主視窗已用與剩餘百分比、視窗長度（Pro 為 1 週）、重置時間（台北）與距今時間、次要視窗（Pro 為「無」屬正常）、模型可用性、`access_token` 到期時間。
- `api` 段：查詢時間、統計區間、本月已用金額與呼叫數／tokens（prompt／completion）、今日已用、本月上限與已達百分比（有設定時）、已過天數與日均、月底推估、最後一次呼叫時間。
- 整理給使用者時重點回報：訂閱的已用百分比與重置時間；API 的本月已用金額（有設上限則含百分比）與月底推估。

## 退出碼與處理

- `0`：成功，回報查詢結果。
- `1`：一般錯誤（參數錯誤、憑證檔缺漏、設定檔寫入失敗）。
- `2`（TOKEN_EXPIRED）：**不可自行 refresh**。請告知使用者需先送一筆極小請求給 `chatgpt/gpt-6.3-astra` 讓閘道完成換發（或在取得同意後代為送一筆），再重跑本腳本。
- `3`（UNAUTHORIZED 401／403）：同上處理。
- `4`：連線／解析失敗，或資料庫查詢失敗（多半是未以 sudo 執行或 `litellm-db` 容器未啟動）；回報錯誤訊息，最多重試一次，仍失敗不臆測。
- `all` 模式若其中一段失敗，另一段仍會輸出，退出碼取第一個非 0 值。

## 主機上沒有此腳本時（首次部署）

- 唯一來源是 repo 根目錄 `usage_openai.py`，不要重新撰寫。
- 用 hub 的 `upload_file` 上傳到 `/tmp`，再執行 `sudo install -m 750 -o root -g root /tmp/usage_openai.py /opt/litellm-proxy/usage_openai.py` 並刪除 `/tmp` 暫存檔。
- 舊的 `check_chatgpt_usage.py`、`check_openai_usage.py` 已合併進本腳本並由主機移除。

## 修改腳本時

- 改 repo 根目錄 `usage_openai.py` → 本機 `python -m py_compile` → 上傳覆蓋主機版本（維持 750 root:root）→ 在主機實測 `all`、`chatgpt`、`api` 與 `--json` → 更新 README 並提交 git。
