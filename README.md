# install-aigw
ai中轉站

## 模型清單與管理 UI 下拉選單

管理後台（`/ui`）的 **Virtual Keys → Settings → Models** 下拉選單與 `GET /v1/models` 皆以 `config.yaml` 的 `model_list` 為來源。

- **只登錄具名模型，不使用通配條目**。LiteLLM 會把 `*`、`z-ai/*` 這類通配條目展開成 `openrouter/…`、`z-ai/…` 的合成名稱（2026-12-14 實測），這些名稱會出現在 `/v1/models` 與管理 UI，但實際呼叫只會得到 `Invalid model name`。展開邏輯在 `litellm/proxy/auth/model_checks._get_wildcard_models`，屬無條件行為，沒有設定可關閉。
- **未登錄的模型直接拒絕**。呼叫不在 `model_list` 的模型會回 `Invalid model name passed in model=… Call /v1/models to view available models for your key.`，需先在 `config.yaml` 登錄並執行 `update_config.sh`。
- **UI 下拉選單無法手動輸入自訂模型名**。這是 LiteLLM 前端 `MultiSelect` 元件的設計：`allowCustomValues` 預設為 `false`，只有少數欄位（例如 pass through routes）開啟該選項。Models 欄位未開啟，因此輸入框僅供搜尋既有選項。若要新增可選模型，請改用 `config.yaml` 登錄後重啟服務。

目前已登錄的具名模型（2026-12-23 更新，共 9 筆，無通配條目）：

- `z-ai/glm-5.3`：純文字模型，**不支援圖片輸入**（直連 OpenRouter 亦回 `No endpoints found that support image input`）。
- `z-ai/glm-5.3-flash`：以 `provider.zdr: true` ＋ `provider.ignore: ["z-ai"]` 雙重限制僅走第三方零資料留存節點；支援圖片輸入。
- `google/gemini-helium`：2026-12-15 取代 `z-ai/glm-5.4`；`provider` 鎖定 `only: ["google-ai-studio/flex"]` 並設 `allow_fallbacks: false`，**不啟用 ZDR**（改走 Google AI Studio Flex 非零留存節點），不設 `ignore`／`require_parameters`；支援圖片輸入，Function Calling 已實測通過。
- `baai/bge-m3`：embedding 模型，供 `mem0.shutokou.cc` 使用。
- `deepseek/deepseek-v4.1-flash-1214`：以 `provider.zdr: true` ＋ `provider.ignore: ["deepseek"]` 雙重限制僅走第三方零資料留存節點，2026-11-10 起放行給 JR、Shor、KZ、YU、River；2026-12-15 由 `deepseek-v4.1-flash-1017` 更名而來（OpenRouter 已無 1217 slug，1214 為最新日期版）；支援圖片輸入（OpenRouter `input_modalities: ["text","image"]`，2026-12-17 經閘道實測回覆「Red」）。
- `deepseek/deepseek-v4.1-flash-1017`：**1214 的備用部署**（2026-12-15 新增），同 `zdr: true` ＋ `ignore: ["deepseek"]`；僅由 `router_settings.fallbacks` 在 1214 失敗時觸發，未列入任何金鑰白名單；支援圖片輸入。
- `anthropic/claude-sonnet-5.5`：具名登錄供管理 UI 顯示，走 OpenRouter 最優路由（2026-12-03 由 claude-sonnet-4.6 升級）；支援圖片輸入。
- `chatgpt/gpt-6.3-astra`：2026-12-16 新增，ChatGPT Pro 200 訂閱經 LiteLLM 原生 `chatgpt/` 提供者（Codex OAuth，單一帳號）。`litellm_params.chatgpt_auth_file` 指向 `/app/data/chatgpt-auth/acct1.json`；單價採 API 牌價 2 折估算（見下方「訂閱模型計價」），會計入成員每日額度；`model_info` 設 `mode: responses`、`supports_vision: true`、`max_input_tokens: 922000`、`max_output_tokens: 128000`；僅放行 JR、KZ、YU、River、Shor。
- `openai/gpt-6.3-astra`：2026-12-23 新增，OpenAI 官方 API 直連（與訂閱版 `chatgpt/gpt-6.3-astra` **獨立並存，不設 fallback**）。`litellm_params.api_key` 由 `add_openai_model.py` 自 `/opt/litellm-proxy/.openai_key`（權限 600 root）讀入；單價採 API 牌價 100% 實扣；`model_info` 同設 `mode: responses`、`supports_vision: true`、`max_input_tokens: 922000`、`max_output_tokens: 128000`；僅放行 JR、Shor。

上述 6 個 OpenRouter 對話模型的 `model_info` 均設 `max_input_tokens: 200000`、`max_output_tokens: 65536`（2026-12-15 以 `patch_model_tokens.py` 寫入並重啟，`/model/info` 已確認回傳；embedding 模型 `baai/bge-m3` 不適用）。`chatgpt/gpt-6.3-astra` 與 `openai/gpt-6.3-astra` 上限皆為 `922000`／`128000`。

## Cline 用戶端的模型清單與圖片能力

Cline 的 LiteLLM 提供者不讀 `GET /v1/models`，而是抓 `GET /v1/model/info`（失敗才退回 `/model/info`），分支位於 `dist/extension.js` 的 `Gmn={litellm:…}` 對照表。2026-12-14 以擴充 4.1.28 追查後，兩個現象的成因如下：

- **同一台機器可能有多份擴充安裝**：桌面版在 `~/.vscode/extensions/saoudrizwan.claude-dev-<版本>/`，code-server 在 `%LOCALAPPDATA%/code-server/Data/extensions/saoudrizwan.claude-dev-<版本>-universal/`，Remote-SSH/WSL 在 `~/.vscode-server/extensions/`。只改桌面版那份，用瀏覽器開的 code-server 視窗完全不受影響；`patch_cline_model_list.py` 會掃描這三處並逐一處理。

- **清單出現 `openrouter/…` 重複名稱**：解析 `/model/info` 時同時以 `litellm_params.model` 與 `model_name` 建立索引（4.1.28 原始碼片段為 `d[h]=w,p&&(d[p]={...w,id:p,name:p})`；4.1.30 起改成 `x` 版 `d[h]=x,p&&(d[p]={...x,id:p,name:p})` 並加上 `.trim()`），因此 `deepseek/deepseek-v4.1-flash-1214` 與 `openrouter/deepseek/deepseek-v4.1-flash-1214` 會並列顯示。後者是閘道內部的 provider 字串，未登錄為可呼叫名稱，選它必然回 `Invalid model name`。閘道端已驗證乾淨（`/v1/models` 僅 6 筆、`LiteLLM_ProxyModelTable` 0 筆、`config.yaml` 無通配條目），重複完全來自擴充端索引機制。2026-12-14 起改在擴充端去重，不讓使用者選到不可用的 id：

```powershell
python patch_cline_model_list.py --dry-run   # 只印出套用後片段，不寫檔
python patch_cline_model_list.py             # 寫入 dist/extension.js，自動備份並以 node --check 驗證
```

腳本只刪除「去掉第一段前綴後仍有同名項目」的鍵，`z-ai/glm-5.4`、`baai/bge-m3` 這類本身含斜線的正常名稱不受影響；寫入後語法檢查失敗會自動還原。錨點支援 4.1.28 與 4.1.30 兩種寫法（實際套用哪版由檔案內容自動判斷），若日後新版又改寫這段 minified 程式碼，腳本會回報「命中錨點次數 0／錨點比對失敗」，屆時需重新抓取片段更新 `VARIANTS`。擴充更新會產生新的版本目錄（`saoudrizwan.claude-dev-<版本>`），更新後需重跑一次（2026-12-17 code-server 自動升到 4.1.30-universal 後重現，即為此因）；桌面版以「Developer: Reload Window」重新載入，code-server 則在瀏覽器分頁重新載入視窗，擴充才會重新載入。

- **`Images: No`**：Cline 以 `/model/info` 回應的 `model_info.supports_vision` 判定圖片能力。LiteLLM 內建對照表只認得 `anthropic/claude-sonnet-5.5`（回 `true`）；`z-ai/glm-5.3-flash`、`google/gemini-helium`、`deepseek/deepseek-v4.1-flash-1214`、`deepseek/deepseek-v4.1-flash-1017` 未設定時回 `null`，UI 便標示 No 並禁止附圖，但閘道實際收圖正常。已於 `config.yaml` 對應模型補上 `model_info.supports_vision: true` 並重啟，`/model/info` 現回 `true`，重跑腳本會因偵測到既有設定而略過：

```bash
sudo python3 patch_model_vision.py --dry-run   # 只預覽插入區段，機密欄位已遮罩
sudo python3 patch_model_vision.py             # 寫入並自動備份 config.yaml.bak.<時間戳>
docker restart litellm-proxy
```

`z-ai/glm-5.3` 為純文字模型，不列入；`anthropic/claude-sonnet-5.5` 由內建對照表回報，無須補設定。`deepseek/deepseek-v4.1-flash-1214` 與 `1017` 於 2026-12-17 補列並補上 `supports_vision: true`。

- **擴充端沒有把 `supports_vision` 帶進 UI 讀的欄位**：4.1.28 的 webview 在「Advanced」面板以 `modelInfo.supportsImages` 顯示 `Images: Yes/No`（`webview-ui/build/assets/index.js` 內為 `YBn=e=>!!e.supportsImages`，模型徽章 `fQn` 也用同一欄位），但擴充解析 `/model/info` 的 `T7t()` 只把能力寫進 `capabilities` 陣列（`qpe(r,"images",!!e.supportsImages)`），回傳物件本身沒有 `supportsImages`。因此閘道即使回 `supports_vision: true`，經下拉選單重新選取後，`planModeLiteLlmModelInfo`／`actModeLiteLlmModelInfo` 仍缺 `supportsImages`，UI 就顯示 `Images: No`。`patch_cline_vision_flag.py` 會在同一段回傳物件補上 `supportsImages`、`supportsPromptCache`、`supportsReasoning` 三個布林值：

```powershell
python patch_cline_vision_flag.py --dry-run   # 只印出套用後片段，不寫檔
python patch_cline_vision_flag.py             # 寫入 dist/extension.js，自動備份並以 node --check 驗證
```

- **`Images` 顯示的是「當前模式」選取的模型**：`planActSeparateModelsSetting` 為 `true` 時 Plan 與 Act 各自保存一份模型快照。2026-12-14 檢查 `mode` 為 `act`、`actModeLiteLlmModelId` 為 `deepseek/deepseek-v4.1-flash-1214`（當時為 1017 版，2026-12-17 前未標 `supports_vision`，閘道端回 `null`），此時面板顯示 `Images: No` 屬正確結果；要看支援圖片的模型，需在該模式把模型換成 `google/gemini-helium` 或 `z-ai/glm-5.3-flash` 後重新選取一次。

- **已選模型的資訊會快取在 `~/.cline/data/globalState.json`**：`planModeLiteLlmModelId`、`planModeLiteLlmModelInfo` 等欄位是上次選取當下的快照。若當時選到不可呼叫的 `openrouter/z-ai/glm-5.4`，即使擴充與閘道都修好，UI 仍會沿用舊快照（`supportsImages: false`）顯示 `Images: No`。修法是把 id 改回 `z-ai/glm-5.4`、`supportsImages` 設 `true`（2026-12-14 已直接修正並備份 `globalState.json.bak.<時間戳>`），或重新載入後在 UI 重新選一次模型讓它重新抓 `/model/info`。
- `~/.cline/data/settings/models.json` 是 OpenAI Compatible 等提供者的自訂模型註冊表，欄位為 `name`、`capabilities`、`supportsVision`；該檔的 `supportsVision` 未設定時，UI 同樣視為不支援圖片。若日後改用 OpenAI Compatible 提供者，需一併補上。

## 圖片（多模態）輸入

2026-12-14 以 64×64 PNG 對閘道與直連 OpenRouter 做對照實測：

- 可正常接收圖片：`z-ai/glm-5.3-flash`、`google/gemini-helium`、`anthropic/claude-sonnet-5.5`（此模型需先登錄，目前已在清單）、`deepseek/deepseek-v4.1-flash-1214`（2026-12-17 實測：64×64 純紅 PNG 經閘道回「Red」，落點 Relace）。
- 不支援圖片：`z-ai/glm-5.3`；直連 OpenRouter 同樣失敗（51 個節點全數不支援），非閘道造成。
- 請求的 `model` 必須照抄 `/v1/models` 的名稱，**不可加 `openrouter/` 前綴**；加了前綴會回 `Invalid model name`。

金鑰白名單異動紀錄（`update_keys.py`）：

- 2026-11-25：Shor 的 glm-5.3 移除。
- 2026-12-03：JR、KZ、YU 額外放行 `z-ai/glm-5.4`；Shor 的 `z-ai/glm-5.2` 升級為 `z-ai/glm-5.4`、`openai/gpt-5.6-luna` 淘汰移除、`anthropic/claude-sonnet-4.6` 升級為 `anthropic/claude-sonnet-5.5`。
- 2026-12-14：River 權限與額度比照 YU（同三模型、rpm 30、預算金額與 24h 週期以 YU 為準）；`stk-clock` 服務帳號無調用權限，`max_budget` 設為 0。
- 2026-12-15：基層額度統一為每日 10（`River` 由 20 下調至 10，`JR`、`YU` 原即 10）；`KZ` 先降為 10 後依指示回復 20；`Shor` 維持 50；`shor_pba_bot`、`mem0.shutokou.cc` 維持 10、`stk-clock` 維持 0。
- 2026-12-15：全員白名單的 `deepseek/deepseek-v4.1-flash-1017` 換發為 `deepseek/deepseek-v4.1-flash-1214`（OpenRouter 無 1217 slug，1214 為最新日期版）；同時新增測試金鑰 `TEST`（白名單、額度、rpm 與基層相同），已於同日驗證完成後刪除。
- 2026-12-15：JR、KZ、YU、River、Shor 白名單的 `z-ai/glm-5.4` 換為 `google/gemini-helium`；`deepseek-1017` 不放入白名單（僅作為 1214 備用）。
- 2026-12-16：新增 `chatgpt/gpt-6.3-astra`，放行 JR、KZ、YU、River、Shor；同日單價由 0 改為 API 牌價 2 折估算（`patch_chatgpt_pricing.py`），使每日額度對訂閱模型也生效；`update_keys.py` 另補上主密鑰取得順序（`AIGW_MASTER_KEY` → `/tmp/mk.txt` → 容器環境 `LITELLM_MASTER_KEY`）。
- 2026-12-23：新增 `openai/gpt-6.3-astra`（OpenAI 官方 API 直連，讀取 `/opt/litellm-proxy/.openai_key`，100% 牌價計費，無 fallback），僅放行 JR、Shor；腳本為 `add_openai_model.py`。

金鑰額度同步（`update_key_quotas.py`）：

- `River` 以 `YU` 的現值為來源，透過 `/key/list?key_alias=YU&return_full_object=true` 取得 `models`、`rpm_limit`、`max_budget`、`budget_duration` 後寫入（同步前須把 `update_key_quotas.py` 的 `SOURCE_ALIAS` 指向 `YU`）。2026-12-15 起 River 額度已獨立固定為每日 10，與 YU 同值，僅在調整 YU 時才需重新同步。
- `stk-clock` 的 `models` 為空集合，LiteLLM 判定 `len(models) == 0` 即「全模型放行」，因此只有 `max_budget=0` 能封鎖。預算檢查只在 LLM 路由（`RouteChecks.is_llm_api_route`）執行，該金鑰的 `/key/list`、`/key/generate` 等管理路由不受影響。
- 主密鑰以環境變數 `AIGW_MASTER_KEY` 提供，未設定時才回退讀取 `/tmp/mk.txt`；`--dry-run` 僅顯示計畫不寫入。若兩者皆不存在，主機上的密鑰只存在於容器環境 `LITELLM_MASTER_KEY`，可於腳本內以 `docker exec litellm-proxy printenv LITELLM_MASTER_KEY` 取值（不得印出內容）。

新增或修改具名模型後，執行 `update_config.sh` 重新套用並重啟服務。

### 每日額度重置時間與手動清空（2026-12-18）

- 每日 `max_budget` 的重置時間由 `litellm_settings` 決定：`timezone: "Asia/Taipei"` ＋ `budget_reset_time: "00:00"`，代表每天台北時間 00:00 重置，換算 UTC 為前一日 `16:00`。未設定時 LiteLLM 預設以 UTC 午夜（台北 08:00）重置。`update_config.sh` 的範本自 2026-11-25 起已含此兩行，但主機 `config.yaml` 直到 2026-12-17 16:00（台北）才實際補上並重啟容器。
- DB `LiteLLM_VerificationToken.budget_reset_at` 以 UTC 儲存；`2026-12-18 16:00:00` 即台北 `2026-12-19 00:00`。2026-12-18 03:40（台北）查得所有成員金鑰 reset_at 皆為該值，且 00:06 的重置工作已實際清空過一次，代表每日台北午夜重置已生效。
- 管理 UI／API 顯示的 `budget_reset_at` 是 UTC，`16:00 UTC` 等於台北隔日 00:00，勿誤判為時間設定錯誤。
- `reset_key_spend.py`：透過管理 API `POST /key/{token}/reset_spend`（`reset_to: 0.0`）清空當日已用額度，會一併更新 spend 計數器並清除快取；可加 `--set-budget ALIAS=AMOUNT` 同時改 `max_budget`，支援 `--dry-run` 與指定別名。
- 2026-12-18 03:40（台北）執行 `sudo python3 reset_key_spend.py --set-budget Shor=50`：全員 spend 歸零，`Shor` 的 `max_budget` 由 2000 調回每日 50（`budget_duration` 仍為 24h）。

## 路由控制（OpenRouter provider 指定）

OpenRouter 的 `provider` 區塊只認 **provider slug**（`z-ai`、`deepseek`、`wafer`…）或偏好參數，不是模型作者名稱，也不是節點顯示名稱。LiteLLM 需寫在 `litellm_params.extra_body.provider` 才會原樣透傳：

- **2026-12-15 起改用「ZDR ＋ ignore」雙重保險**：`zdr: true` 只放行零資料留存（Zero Data Retention）節點，加上 `ignore: ["z-ai"]`／`ignore: ["deepseek"]` 明確排除原廠 slug，兩道限制並存。目前 `z-ai/glm-5.3`、`z-ai/glm-5.3-flash`、`deepseek/deepseek-v4.1-flash-1214`、`deepseek/deepseek-v4.1-flash-1017`（備用）均設 `zdr: true` ＋ `ignore`（glm-5.3 保留 `require_parameters: true` 維持工具呼叫）。欄位定義見 https://openrouter.ai/docs/guides/routing/provider-selection#zero-data-retention-enforcement。
- **`google/gemini-helium` 改鎖定 Google AI Studio Flex**：`only: ["google-ai-studio/flex"]` ＋ `allow_fallbacks: false`，不設 `zdr`／`ignore`／`require_parameters`；Flex 屬非零留存節點，依需求關閉 ZDR。slug 形如 `provider[/variant][/region][/tier]`，完整寫法直式對準 flex 端點。
- 2026-12-15 實測（`/v1/chat/completions` 回應的 `provider` 欄位）：`glm-5.3 → Wafer`、`glm-5.3-flash → InferenceNet`、`deepseek-1214 → Relace`、`deepseek-1017 → Relace`、`gemini-helium → Google AI Studio`（工具呼叫 `finish_reason=tool_calls` 通過）。
- **DeepSeek 備用**：`router_settings.fallbacks` 設 `deepseek/deepseek-v4.1-flash-1214 -> ["deepseek/deepseek-v4.1-flash-1017"]`，1214 失敗時由閘道自動切換到 1017 部署；1017 不出現在金鑰白名單，只能由 fallback 觸發。
- 其他慣例：只想用原廠用 `order: ["z-ai"]` + `require_parameters: true`；只想排除特定節點用 `ignore: ["slug"]`；`allow_fallbacks` 未設定時預設 `true`。
- glm 換 gemini 與 1017 備用的設定變更腳本為 `migrate_gemini_flex.py`（同樣支援 `--dry-run`、自動備份、原地寫入）。

調整路由可直接用腳本改檔（會自動備份成 `config.yaml.bak.<時間戳>`）：

```bash
sudo python3 patch_openrouter_routing.py --dry-run   # 先看差異，內容含遮罩金鑰
sudo python3 patch_openrouter_routing.py             # 實際寫入
docker restart litellm-proxy
```

## ChatGPT Pro 200 訂閱串接（方案 A，2026-12-16）

- 映像檔由 `1.102.0` 升級為 `1.115.0.dev2`（`ghcr.io/berriai/litellm:main-latest`）；新版才支援 `litellm_params.chatgpt_auth_file`。
- 新版映像檔預設以 `uid=65532`（nonroot）執行，讀不到原本 600 root 的 `/app/config.yaml` 而重啟循環；`docker-compose.yml` 的 `litellm` 服務已加 `user: "0:0"`，沿用原 root 權限格局。
- `docker-compose.yml` 新增 `./data/chatgpt-auth:/app/data/chatgpt-auth` 掛載（可讀寫，供 refresh token 回寫）。
- OAuth 憑證檔 `acct1.json` 置於 `/opt/litellm-proxy/data/chatgpt-auth/acct1.json`（目錄 700、檔案 600 root）；本機留存於 repo 的 `chatgpt-auth/`，該目錄已列入 `.gitignore`。
- 訂閱帳號可用型號（2026-12-16 實測 OK，經 Codex 通道）：`gpt-6.3-astra`、`gpt-6.2-astra`、`gpt-6.2-sol`、`gpt-6.1-sol`、`gpt-6.1-terra`、`gpt-6-sol`、`gpt-6-astra`、`gpt-6-luna`、`gpt-5.6-luna`。清單內 `gpt-5.4-pro`、`gpt-5.3-codex`、`gpt-5.2*`、`gpt-5.3-*`、`gpt-5.1-codex-*`、`gpt-6-rosalind`、`*-law` 會回 `not supported when using Codex with a ChatGPT account`。
- 2026-12-16 先只開放 `chatgpt/gpt-6.3-astra`；`router_settings` 補 `allowed_fails: 3`、`cooldown_time: 60`（保留既有 fallbacks）。
- 設定變更腳本：`add_chatgpt_model.py`、`patch_chatgpt_pricing.py`（均支援 `--dry-run`、自動備份 `config.yaml.bak.<timestamp>`）。

### 用量查詢（唯讀腳本，2026-12-17 起；2026-12-23 合併）

- 單一腳本 `/opt/litellm-proxy/usage_openai.py`（root:root、750，repo 同步保存 `usage_openai.py`）同時處理兩個來源，取代原 `check_chatgpt_usage.py` 與 `check_openai_usage.py`（兩者已移除）：
  - `chatgpt`：訂閱型 `chatgpt/gpt-6.3-astra` 每週額度（2026-12-17 起）。查詢端點為 `GET https://chatgpt.com/backend-api/wham/usage`，帶 `Authorization: Bearer <access_token>` 與 `ChatGPT-Account-Id`，與 Codex 客戶端相同。
  - `api`：API 型 `openai/gpt-6.3-astra` 本月用量與上限百分比（2026-12-23 起）。來源 LiteLLM DB `LiteLLM_SpendLogs`（`docker exec litellm-db psql`，僅 SELECT），台北時間月初切分，100% 牌價。
  - 不帶範圍參數時為 `all`（兩者都查）。
- **唯讀保證（避免權杖失效）**：LiteLLM 的 `llms/chatgpt/authenticator.py` 對 `acct1.json` 沒有跨進程檔案鎖，若外部程式也拿 `refresh_token` 去換發，舊 token 會立即作廢並讓閘道被迫重新登入。因此腳本只讀 `access_token`、`account_id`、`expires_at`，**不讀取 `refresh_token`、不換發、不寫任何檔案**；refresh 的唯一角色永遠是 `litellm-proxy`。
- 憑證過期或 API 回 `401`／`403` 時，腳本不重試、不自行 refresh，只回傳退出碼並提示先送一筆極小請求給 `chatgpt/gpt-6.3-astra` 讓閘道完成換發後再重跑。
- 回應中的 `email`、`user_id`、`account_id` 一律不輸出；`api` 段只 SELECT，不讀 `.openai_key`。
- 用法：

```bash
sudo python3 /opt/litellm-proxy/usage_openai.py                 # 兩者都查（人類可讀，台北時間）
sudo python3 /opt/litellm-proxy/usage_openai.py chatgpt         # 只查訂閱週額度
sudo python3 /opt/litellm-proxy/usage_openai.py api             # 只查 API 本月用量
sudo python3 /opt/litellm-proxy/usage_openai.py all --json      # 單行 JSON（{"chatgpt":…, "api":…}）
```

- 退出碼：`0` 成功、`1` 一般錯誤、`2` 權杖已過期（chatgpt）、`3` 未授權 401／403（chatgpt）、`4` 連線／解析／DB 失敗；`all` 模式其中一段失敗另一段仍輸出，退出碼取第一個非 0。
- 2026-12-17 實測輸出：方案 `pro`、已用 `14%`（剩餘 `86%`）、主視窗長度 1 週、重置時間 `2026-12-23 17:56:31`（台北）、次要視窗無、`gpt-6-astra` 可用、`access_token` 到期 `2026-12-26 20:47:53`（台北）；查詢後 `acct1.json` 未被修改。
- Cline 封裝：專案 skill `.cline/skills/usage-openai/SKILL.md`（名稱 `usage-openai`，合併原 `chatgpt-usage` 與 `openai-usage`），描述涵蓋「用量」「GPT 週額度」「ChatGPT 用量」「還剩多少額度」「什麼時候重置」「OpenAI 用量」「API key 本月花了多少」「OpenAI 月度上限」等說法；可在對話輸入 `/usage-openai` 直接觸發，或由 Cline 依描述自動載入。SKILL.md 只寫操作流程與唯讀紅線，腳本唯一來源仍是 repo 根目錄的 `usage_openai.py`（避免兩份漂移）。採 Skill 而非 Rule（Rule 常駐會多吃 context）或 Workflow（舊式手動流程清單，無法隨需載入與描述驅動自動觸發）。
### 訂閱模型計價（2026-12-16 起）

- 訂閱用量不是免費；改用「牌價 × `DISCOUNT`」估算等值費用，讓成員每日 `max_budget` 對訂閱模型同樣生效。`DISCOUNT` 目前為 `0.2`（2 折），調整只需改 `patch_chatgpt_pricing.py` 的 `DISCOUNT` 後重跑。
- 牌價取自 `litellm.model_cost['gpt-6.3-astra']`，實際寫入 `litellm_params` 的值：
  - `input_cost_per_token`: `0.0000016`（牌價 8e-6）
  - `output_cost_per_token`: `0.000008`（牌價 40e-6）
  - `input_cost_per_token_above_272k_tokens`: `0.0000032`（牌價 16e-6）
  - `output_cost_per_token_above_272k_tokens`: `0.000012`（牌價 60e-6）
  - `cache_read_input_token_cost`: `0.00000008`（牌價 4e-7）
  - `cache_creation_input_token_cost`: `0.000002`（牌價 1e-5）
- 272k 分段規則沿用 LiteLLM／OpenAI 語意：`prompt_tokens` 超過 272000 時整筆輸入與輸出改按分段價計。
- 驗證：實測經閘道呼叫（prompt 1633／completion 5）`spend = 0.0026528`，與 `1633 × 1.6e-6 + 5 × 8e-6` 完全相符；另以 `/model/info` 的 `model_info` 離線試算 300000／1000 → `$0.96 + $0.012`、900000／5000 → `$2.88 + $0.06`，分段價生效。以 `$10` 額度換算，150k 輸入的單次呼叫約 `$0.24`。
- 注意：`LiteLLM_SpendLogs` 中 2026-12-16 14:15 前的 12 筆 `chatgpt/gpt-6.3-astra` 紀錄仍是 `spend = 0`（當時單價為 0，皆以主密鑰呼叫），不會回溯補計。

### OpenRouter 具名模型靜態費率補齊（2026-12-16 起）

- LiteLLM 內建 `model_cost` 僅收錄 `openrouter/google/gemini-helium`，其餘 5 支 OpenRouter 對話模型（`z-ai/glm-5.3`、`z-ai/glm-5.3-flash`、`deepseek/deepseek-v4.1-flash-1214`、`deepseek/deepseek-v4.1-flash-1017`、`anthropic/claude-sonnet-5.5`）在 `/v1/model/info` 原先回傳 `None`，導致入口網顯示「未定價」。
- 透過 `patch_openrouter_pricing.py` 從 OpenRouter 公開清單（`https://openrouter.ai/api/v1/models`）讀取 `pricing`（`prompt`、`completion`、`input_cache_read`、`input_cache_write`），寫入各模型 `litellm_params` 後重啟：
  - `z-ai/glm-5.3`：input `6.97e-8`、output `1.4e-6`、cache_read `6.89e-8`（每百萬 `$0.0697` / `$1.40`）
  - `z-ai/glm-5.3-flash`：input `7.4e-8`、output `2.4e-7`、cache_read `2e-8`（每百萬 `$0.074` / `$0.24`）
  - `deepseek/deepseek-v4.1-flash-1214`：input `1.5e-7`、output `6e-7`、cache_read `3e-9`（每百萬 `$0.15` / `$0.60`，註：OpenRouter 另有尖峰時段 `overrides`）
  - `deepseek/deepseek-v4.1-flash-1017`：input `4.5e-8`、output `2.5e-7`、cache_read `2.5e-9`（每百萬 `$0.045` / `$0.25`）
  - `google/gemini-helium`：input `7.5e-7`、output `3.75e-6`、cache_read `3.75e-8`、cache_write `4.16666667e-8`（每百萬 `$0.75` / `$3.75`，為 flex 半價；主清單回傳的 `$1.50` / `$7.50` 是一般牌價）
  - `anthropic/claude-sonnet-5.5`：input `2e-6`、output `1e-5`、cache_read `1e-7`、cache_write `2.5e-6`（每百萬 `$2.00` / `$10.00`）
- `google/gemini-helium` 在 `config.yaml` 以 `only: ["google-ai-studio/flex"]` 鎖定 flex 通道，OpenRouter 主清單 `/api/v1/models` 只回一般牌價；腳本以 `ENDPOINT_TAG_OVERRIDES` 改抓 `/api/v1/models/{id}/endpoints`，取 `tag == "google-ai-studio/flex"` 的 `pricing`（2026-12-16 實測 `prompt 7.5e-7`、`completion 3.75e-6`）。同模型另有 `google-ai-studio`（一般價）、`google-vertex/global/priority`、`google-ai-studio/priority`（`2.7e-6` / `1.35e-5`）等端點，不可混用。
- 2026-12-16 經閘道實測 `google/gemini-helium`（prompt 36／reasoning 5）：回應 `usage.cost = 4.575e-5`，正好等於 `36 × 7.5e-7 + 5 × 3.75e-6`，確認實際計費即為 flex 半價。
- 若需同步 OpenRouter 最新牌價，直接重跑 `patch_openrouter_pricing.py`（支援 `--dry-run`、自動備份）並重啟 `litellm` 容器即可。

## OpenAI API 本月用量查詢（`usage_openai.py api`，2026-12-23 起）

- 已合併進 `usage_openai.py`（原 `check_openai_usage.py` 已移除），查詢 `openai/gpt-6.3-astra` 本月用量。
- **不使用 OpenAI 官方帳單 API**：`GET https://api.openai.com/v1/organization/costs` 需 Admin key（`sk-admin-…`、scope `api.usage.read`）；目前 `/opt/litellm-proxy/.openai_key` 為 `sk-proj-` 專案金鑰，實測回 `403 missing scopes: api.usage.read`，故改由閘道 DB 統計（100% 牌價，與 OpenAI 計費同公式）。
- 本月上限為自訂值，優先序：`--limit <USD>` > 環境變數 `OPENAI_MONTHLY_BUDGET` > 設定檔 `/opt/litellm-proxy/.openai_monthly_budget`；三者皆無時只顯示金額、不顯示百分比（目前未設上限）。

```bash
sudo python3 /opt/litellm-proxy/usage_openai.py api                   # 人類可讀（台北時間）
sudo python3 /opt/litellm-proxy/usage_openai.py api --json            # 單行 JSON
sudo python3 /opt/litellm-proxy/usage_openai.py api --set-limit 200   # 寫入上限設定檔（off 可清除）
sudo python3 /opt/litellm-proxy/usage_openai.py api --limit 200       # 本次臨時指定上限，不寫檔
```

- 輸出包含：查詢時間、統計區間、本月已用金額與呼叫數／tokens、今日已用、本月上限與已達百分比（有設定時）、已過天數與月底推估金額、最後一次呼叫時間。
- 退出碼：`0` 成功、`1` 一般錯誤、`4` 資料庫或連線失敗。

## 驗證工具

- `check_glm_routing.py`：送出極短請求，再用 generation id 向 OpenRouter 查 `provider_name`，確認實際落點與成本。金鑰一律遮罩輸出。
- `smoke_tool_call.py`：對具名模型各送一筆帶 `tools` 的請求，確認 `finish_reason=tool_calls`，用來驗證 `provider.zdr` 之後 Function Calling 仍正常（2026-12-15 以 TEST 金鑰實測 `glm-5.3-flash → Fireworks`、`deepseek-1214 → Relace`、`glm-5.4 → Modal` 全數通過）。


