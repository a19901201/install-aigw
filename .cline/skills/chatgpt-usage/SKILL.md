---
name: chatgpt-usage
description: 查詢 aigw 閘道串接的 ChatGPT Pro 訂閱每週額度已用百分比與重置時間（唯讀，不動權杖）。當使用者問「GPT 週額度」「ChatGPT 用量」「還剩多少額度」「什麼時候重置」「查 GPT 用量」或要確認 chatgpt/gpt-6.3-astra 額度是否用完時使用。
---

# ChatGPT 週額度查詢（chatgpt-usage）

## 用途與範圍

- 查詢 ChatGPT Pro 訂閱（`chatgpt/gpt-6.3-astra`）的每週視窗用量與重置時間。
- 資料來源：主機 `aigw.shutokou.cc` 上的唯讀腳本 `/opt/litellm-proxy/check_chatgpt_usage.py`，呼叫 `GET https://chatgpt.com/backend-api/wham/usage`。
- 僅適用於 `install-aigw` 專案。

## 不可違反的唯讀紅線

- 腳本只讀 `/opt/litellm-proxy/data/chatgpt-auth/acct1.json` 的 `access_token`、`account_id`、`expires_at`。
- **絕不讀取或使用 `refresh_token`，不自行換發權杖，不寫入 `acct1.json` 或任何檔案。**
- 原因：LiteLLM `llms/chatgpt/authenticator.py` 對 `acct1.json` 沒有跨進程檔案鎖，外部若自行 refresh 會讓舊 token 立即作廢、閘道被迫重登。refresh 的唯一角色永遠是 `litellm-proxy`。
- 不得輸出 `email`、`user_id`、`account_id`、`access_token`、`refresh_token` 等任何內容。

## 執行方式（擇一）

1. 透過本機 hub 呼叫（預設，PowerShell）：

```powershell
$script = 'sudo -n python3 /opt/litellm-proxy/check_chatgpt_usage.py'
$body = @{ tool='run_script'; args=@{ project='install-aigw'; sudo=$true; interpreter='bash'; timeout_s=30; script=$script } } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/call' -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 5
```

輸出在回應的 `.result` 欄位。

2. SSH 登入主機後執行：`sudo python3 /opt/litellm-proxy/check_chatgpt_usage.py`
3. 需要機器可讀時加 `--json`（單行 JSON）。

## 輸出判讀

- 人類可讀輸出包含：查詢時間（台北）、方案、`allowed`／`limit_reached`、主視窗已用與剩餘百分比、視窗長度（Pro 為 1 週）、重置時間（台北）與距今時間、模型可用性、`access_token` 到期時間。
- 次要視窗為「無」是正常（Pro 方案僅有週視窗）。
- 整理給使用者時重點回報：已用百分比、重置時間（台北）、距離重置還多久；其餘欄位視需要再提。

## 退出碼與處理

- `0`：成功，回報查詢結果。
- `2`（TOKEN_EXPIRED）：**不可自行 refresh**。請告知使用者需先送一筆極小請求給 `chatgpt/gpt-6.3-astra` 讓閘道完成換發（或在取得同意後代為送一筆），再重跑本腳本。
- `3`（UNAUTHORIZED 401／403）：同上處理。
- `4`（HTTP／連線失敗）：回報錯誤訊息，最多重試一次；仍失敗就回報不臆測。
- `1`（一般錯誤，多半是找不到憑證檔或權限不足）：檢查 `/opt/litellm-proxy/data/chatgpt-auth/acct1.json` 存在與權限（root 600）。

## 主機上沒有此腳本時（首次部署）

- 唯一來源是 repo 根目錄 `check_chatgpt_usage.py`，不要重新撰寫。
- 用 hub 的 `upload_file` 上傳到 `/tmp`，再執行 `sudo install -m 750 -o root -g root /tmp/check_chatgpt_usage.py /opt/litellm-proxy/check_chatgpt_usage.py` 並刪除 `/tmp` 暫存檔。

## 修改腳本時

- 改 repo 根目錄 `check_chatgpt_usage.py` → 本機 `python -m py_compile` → 上傳覆蓋主機版本（維持 750 root:root）→ 在主機實測一次人類可讀與 `--json` → 更新 README 並提交 git。