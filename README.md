# install-aigw
ai中轉站

## 模型清單與管理 UI 下拉選單

管理後台（`/ui`）的 **Virtual Keys → Settings → Models** 下拉選單與 `GET /v1/models` 皆以 `config.yaml` 的 `model_list` 為來源。

- **只登錄具名模型，不使用通配條目**。LiteLLM 會把 `*`、`z-ai/*` 這類通配條目展開成 `openrouter/…`、`z-ai/…` 的合成名稱（2026-12-14 實測），這些名稱會出現在 `/v1/models` 與管理 UI，但實際呼叫只會得到 `Invalid model name`。展開邏輯在 `litellm/proxy/auth/model_checks._get_wildcard_models`，屬無條件行為，沒有設定可關閉。
- **未登錄的模型直接拒絕**。呼叫不在 `model_list` 的模型會回 `Invalid model name passed in model=… Call /v1/models to view available models for your key.`，需先在 `config.yaml` 登錄並執行 `update_config.sh`。
- **UI 下拉選單無法手動輸入自訂模型名**。這是 LiteLLM 前端 `MultiSelect` 元件的設計：`allowCustomValues` 預設為 `false`，只有少數欄位（例如 pass through routes）開啟該選項。Models 欄位未開啟，因此輸入框僅供搜尋既有選項。若要新增可選模型，請改用 `config.yaml` 登錄後重啟服務。

目前已登錄的具名模型（2026-12-15 更新，共 7 筆，無通配條目）：

- `z-ai/glm-5.3`：純文字模型，**不支援圖片輸入**（直連 OpenRouter 亦回 `No endpoints found that support image input`）。
- `z-ai/glm-5.3-flash`：以 `provider.zdr: true` ＋ `provider.ignore: ["z-ai"]` 雙重限制僅走第三方零資料留存節點；支援圖片輸入。
- `google/gemini-4-hydrogen`：2026-12-15 取代 `z-ai/glm-5.4`；`provider` 鎖定 `only: ["google-ai-studio/flex"]` 並設 `allow_fallbacks: false`，**不啟用 ZDR**（改走 Google AI Studio Flex 非零留存節點），不設 `ignore`／`require_parameters`；支援圖片輸入，Function Calling 已實測通過。
- `baai/bge-m3`：embedding 模型，供 `mem0.shutokou.cc` 使用。
- `deepseek/deepseek-v4.1-flash-1214`：以 `provider.zdr: true` ＋ `provider.ignore: ["deepseek"]` 雙重限制僅走第三方零資料留存節點，2026-11-10 起放行給 JR、Shor、KZ、YU、River；2026-12-15 由 `deepseek-v4.1-flash-1017` 更名而來（OpenRouter 已無 1217 slug，1214 為最新日期版）；純文字模型。
- `deepseek/deepseek-v4.1-flash-1017`：**1214 的備用部署**（2026-12-15 新增），同 `zdr: true` ＋ `ignore: ["deepseek"]`；僅由 `router_settings.fallbacks` 在 1214 失敗時觸發，未列入任何金鑰白名單。
- `anthropic/claude-sonnet-5.5`：具名登錄供管理 UI 顯示，走 OpenRouter 最優路由（2026-12-03 由 claude-sonnet-4.6 升級）；支援圖片輸入。

上述 6 個對話模型的 `model_info` 均設 `max_input_tokens: 200000`、`max_output_tokens: 65536`（2026-12-15 以 `patch_model_tokens.py` 寫入並重啟，`/model/info` 已確認回傳；embedding 模型 `baai/bge-m3` 不適用）。

## Cline 用戶端的模型清單與圖片能力

Cline 的 LiteLLM 提供者不讀 `GET /v1/models`，而是抓 `GET /v1/model/info`（失敗才退回 `/model/info`），分支位於 `dist/extension.js` 的 `Gmn={litellm:…}` 對照表。2026-12-14 以擴充 4.1.28 追查後，兩個現象的成因如下：

- **同一台機器可能有多份擴充安裝**：桌面版在 `~/.vscode/extensions/saoudrizwan.claude-dev-<版本>/`，code-server 在 `%LOCALAPPDATA%/code-server/Data/extensions/saoudrizwan.claude-dev-<版本>-universal/`，Remote-SSH/WSL 在 `~/.vscode-server/extensions/`。只改桌面版那份，用瀏覽器開的 code-server 視窗完全不受影響；`patch_cline_model_list.py` 會掃描這三處並逐一處理。

- **清單出現 `openrouter/…` 重複名稱**：解析 `/model/info` 時同時以 `litellm_params.model` 與 `model_name` 建立索引（原始碼片段為 `d[h]=w,p&&(d[p]={...w,id:p,name:p})`），因此 `deepseek/deepseek-v4.1-flash-1214` 與 `openrouter/deepseek/deepseek-v4.1-flash-1214` 會並列顯示。後者是閘道內部的 provider 字串，未登錄為可呼叫名稱，選它必然回 `Invalid model name`。閘道端已驗證乾淨（`/v1/models` 僅 6 筆、`LiteLLM_ProxyModelTable` 0 筆、`config.yaml` 無通配條目），重複完全來自擴充端索引機制。2026-12-14 起改在擴充端去重，不讓使用者選到不可用的 id：

```powershell
python patch_cline_model_list.py --dry-run   # 只印出套用後片段，不寫檔
python patch_cline_model_list.py             # 寫入 dist/extension.js，自動備份並以 node --check 驗證
```

腳本只刪除「去掉第一段前綴後仍有同名項目」的鍵，`z-ai/glm-5.4`、`baai/bge-m3` 這類本身含斜線的正常名稱不受影響；寫入後語法檢查失敗會自動還原。擴充更新會產生新的版本目錄（`saoudrizwan.claude-dev-<版本>`），更新後需重跑一次；桌面版以「Developer: Reload Window」重新載入，code-server 則在瀏覽器分頁重新載入視窗，擴充才會重新載入。

- **`Images: No`**：Cline 以 `/model/info` 回應的 `model_info.supports_vision` 判定圖片能力。LiteLLM 內建對照表只認得 `anthropic/claude-sonnet-5.5`（回 `true`）；`z-ai/glm-5.3-flash`、`google/gemini-4-hydrogen` 未設定時回 `null`，UI 便標示 No 並禁止附圖，但閘道實際收圖正常。已於 `config.yaml` 對應模型補上 `model_info.supports_vision: true` 並重啟，`/model/info` 現回 `true`，重跑腳本會因偵測到既有設定而略過：

```bash
sudo python3 patch_model_vision.py --dry-run   # 只預覽插入區段，機密欄位已遮罩
sudo python3 patch_model_vision.py             # 寫入並自動備份 config.yaml.bak.<時間戳>
docker restart litellm-proxy
```

`z-ai/glm-5.3` 為純文字模型，不列入；`anthropic/claude-sonnet-5.5` 由內建對照表回報，無須補設定。

- **擴充端沒有把 `supports_vision` 帶進 UI 讀的欄位**：4.1.28 的 webview 在「Advanced」面板以 `modelInfo.supportsImages` 顯示 `Images: Yes/No`（`webview-ui/build/assets/index.js` 內為 `YBn=e=>!!e.supportsImages`，模型徽章 `fQn` 也用同一欄位），但擴充解析 `/model/info` 的 `T7t()` 只把能力寫進 `capabilities` 陣列（`qpe(r,"images",!!e.supportsImages)`），回傳物件本身沒有 `supportsImages`。因此閘道即使回 `supports_vision: true`，經下拉選單重新選取後，`planModeLiteLlmModelInfo`／`actModeLiteLlmModelInfo` 仍缺 `supportsImages`，UI 就顯示 `Images: No`。`patch_cline_vision_flag.py` 會在同一段回傳物件補上 `supportsImages`、`supportsPromptCache`、`supportsReasoning` 三個布林值：

```powershell
python patch_cline_vision_flag.py --dry-run   # 只印出套用後片段，不寫檔
python patch_cline_vision_flag.py             # 寫入 dist/extension.js，自動備份並以 node --check 驗證
```

- **`Images` 顯示的是「當前模式」選取的模型**：`planActSeparateModelsSetting` 為 `true` 時 Plan 與 Act 各自保存一份模型快照。2026-12-14 檢查 `mode` 為 `act`、`actModeLiteLlmModelId` 為 `deepseek/deepseek-v4.1-flash-1214`（當時為 1017 版，純文字），此時面板顯示 `Images: No` 屬正確結果；要看支援圖片的模型，需在該模式把模型換成 `google/gemini-4-hydrogen` 或 `z-ai/glm-5.3-flash` 後重新選取一次。

- **已選模型的資訊會快取在 `~/.cline/data/globalState.json`**：`planModeLiteLlmModelId`、`planModeLiteLlmModelInfo` 等欄位是上次選取當下的快照。若當時選到不可呼叫的 `openrouter/z-ai/glm-5.4`，即使擴充與閘道都修好，UI 仍會沿用舊快照（`supportsImages: false`）顯示 `Images: No`。修法是把 id 改回 `z-ai/glm-5.4`、`supportsImages` 設 `true`（2026-12-14 已直接修正並備份 `globalState.json.bak.<時間戳>`），或重新載入後在 UI 重新選一次模型讓它重新抓 `/model/info`。
- `~/.cline/data/settings/models.json` 是 OpenAI Compatible 等提供者的自訂模型註冊表，欄位為 `name`、`capabilities`、`supportsVision`；該檔的 `supportsVision` 未設定時，UI 同樣視為不支援圖片。若日後改用 OpenAI Compatible 提供者，需一併補上。

## 圖片（多模態）輸入

2026-12-14 以 64×64 PNG 對閘道與直連 OpenRouter 做對照實測：

- 可正常接收圖片：`z-ai/glm-5.3-flash`、`google/gemini-4-hydrogen`、`anthropic/claude-sonnet-5.5`（此模型需先登錄，目前已在清單）。
- 不支援圖片：`z-ai/glm-5.3`；直連 OpenRouter 同樣失敗（51 個節點全數不支援），非閘道造成。
- 請求的 `model` 必須照抄 `/v1/models` 的名稱，**不可加 `openrouter/` 前綴**；加了前綴會回 `Invalid model name`。

金鑰白名單異動紀錄（`update_keys.py`）：

- 2026-11-25：Shor 的 glm-5.3 移除。
- 2026-12-03：JR、KZ、YU 額外放行 `z-ai/glm-5.4`；Shor 的 `z-ai/glm-5.2` 升級為 `z-ai/glm-5.4`、`openai/gpt-5.6-luna` 淘汰移除、`anthropic/claude-sonnet-4.6` 升級為 `anthropic/claude-sonnet-5.5`。
- 2026-12-14：River 權限與額度比照 YU（同三模型、rpm 30、預算金額與 24h 週期以 YU 為準）；`stk-clock` 服務帳號無調用權限，`max_budget` 設為 0。
- 2026-12-15：基層額度統一為每日 10（`River` 由 20 下調至 10，`JR`、`YU` 原即 10）；`KZ` 先降為 10 後依指示回復 20；`Shor` 維持 50；`shor_pba_bot`、`mem0.shutokou.cc` 維持 10、`stk-clock` 維持 0。
- 2026-12-15：全員白名單的 `deepseek/deepseek-v4.1-flash-1017` 換發為 `deepseek/deepseek-v4.1-flash-1214`（OpenRouter 無 1217 slug，1214 為最新日期版）；同時新增測試金鑰 `TEST`（白名單、額度、rpm 與基層相同），已於同日驗證完成後刪除。
- 2026-12-15：JR、KZ、YU、River、Shor 白名單的 `z-ai/glm-5.4` 換為 `google/gemini-4-hydrogen`；`deepseek-1017` 不放入白名單（僅作為 1214 備用）。

金鑰額度同步（`update_key_quotas.py`）：

- `River` 以 `YU` 的現值為來源，透過 `/key/list?key_alias=YU&return_full_object=true` 取得 `models`、`rpm_limit`、`max_budget`、`budget_duration` 後寫入（同步前須把 `update_key_quotas.py` 的 `SOURCE_ALIAS` 指向 `YU`）。2026-12-15 起 River 額度已獨立固定為每日 10，與 YU 同值，僅在調整 YU 時才需重新同步。
- `stk-clock` 的 `models` 為空集合，LiteLLM 判定 `len(models) == 0` 即「全模型放行」，因此只有 `max_budget=0` 能封鎖。預算檢查只在 LLM 路由（`RouteChecks.is_llm_api_route`）執行，該金鑰的 `/key/list`、`/key/generate` 等管理路由不受影響。
- 主密鑰以環境變數 `AIGW_MASTER_KEY` 提供，未設定時才回退讀取 `/tmp/mk.txt`；`--dry-run` 僅顯示計畫不寫入。若兩者皆不存在，主機上的密鑰只存在於容器環境 `LITELLM_MASTER_KEY`，可於腳本內以 `docker exec litellm-proxy printenv LITELLM_MASTER_KEY` 取值（不得印出內容）。

新增或修改具名模型後，執行 `update_config.sh` 重新套用並重啟服務。

## 路由控制（OpenRouter provider 指定）

OpenRouter 的 `provider` 區塊只認 **provider slug**（`z-ai`、`deepseek`、`wafer`…）或偏好參數，不是模型作者名稱，也不是節點顯示名稱。LiteLLM 需寫在 `litellm_params.extra_body.provider` 才會原樣透傳：

- **2026-12-15 起改用「ZDR ＋ ignore」雙重保險**：`zdr: true` 只放行零資料留存（Zero Data Retention）節點，加上 `ignore: ["z-ai"]`／`ignore: ["deepseek"]` 明確排除原廠 slug，兩道限制並存。目前 `z-ai/glm-5.3`、`z-ai/glm-5.3-flash`、`deepseek/deepseek-v4.1-flash-1214`、`deepseek/deepseek-v4.1-flash-1017`（備用）均設 `zdr: true` ＋ `ignore`（glm-5.3 保留 `require_parameters: true` 維持工具呼叫）。欄位定義見 https://openrouter.ai/docs/guides/routing/provider-selection#zero-data-retention-enforcement。
- **`google/gemini-4-hydrogen` 改鎖定 Google AI Studio Flex**：`only: ["google-ai-studio/flex"]` ＋ `allow_fallbacks: false`，不設 `zdr`／`ignore`／`require_parameters`；Flex 屬非零留存節點，依需求關閉 ZDR。slug 形如 `provider[/variant][/region][/tier]`，完整寫法直式對準 flex 端點。
- 2026-12-15 實測（`/v1/chat/completions` 回應的 `provider` 欄位）：`glm-5.3 → Wafer`、`glm-5.3-flash → InferenceNet`、`deepseek-1214 → Relace`、`deepseek-1017 → Relace`、`gemini-4-hydrogen → Google AI Studio`（工具呼叫 `finish_reason=tool_calls` 通過）。
- **DeepSeek 備用**：`router_settings.fallbacks` 設 `deepseek/deepseek-v4.1-flash-1214 -> ["deepseek/deepseek-v4.1-flash-1017"]`，1214 失敗時由閘道自動切換到 1017 部署；1017 不出現在金鑰白名單，只能由 fallback 觸發。
- 其他慣例：只想用原廠用 `order: ["z-ai"]` + `require_parameters: true`；只想排除特定節點用 `ignore: ["slug"]`；`allow_fallbacks` 未設定時預設 `true`。
- glm 換 gemini 與 1017 備用的設定變更腳本為 `migrate_gemini_flex.py`（同樣支援 `--dry-run`、自動備份、原地寫入）。

調整路由可直接用腳本改檔（會自動備份成 `config.yaml.bak.<時間戳>`）：

```bash
sudo python3 patch_openrouter_routing.py --dry-run   # 先看差異，內容含遮罩金鑰
sudo python3 patch_openrouter_routing.py             # 實際寫入
docker restart litellm-proxy
```

## 驗證工具

- `check_glm_routing.py`：送出極短請求，再用 generation id 向 OpenRouter 查 `provider_name`，確認實際落點與成本。金鑰一律遮罩輸出。
- `smoke_tool_call.py`：對具名模型各送一筆帶 `tools` 的請求，確認 `finish_reason=tool_calls`，用來驗證 `provider.zdr` 之後 Function Calling 仍正常（2026-12-15 以 TEST 金鑰實測 `glm-5.3-flash → Fireworks`、`deepseek-1214 → Relace`、`glm-5.4 → Modal` 全數通過）。


