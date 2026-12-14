# 公告：DeepSeek V4.1 Flash 更新為 1214 版，glm／deepseek 改用 ZDR 路由

2026-12-15 閘道異動，請各使用者同步調整用戶端設定。

## 模型更名

- 原模型 `deepseek/deepseek-v4.1-flash-1017` 已更名為 `deepseek/deepseek-v4.1-flash-1214`（OpenRouter 最新日期版；官方清單並無 1217 slug）。
- 舊名稱已不再放行，呼叫會回 403；請把 Cline 等用戶端的模型名稱改為 `deepseek/deepseek-v4.1-flash-1214`。
- 模型名稱請完整使用，僅寫 `deepseek` 無法路由。

## 模型更換與備用

- `z-ai/glm-5.4` 已下線，改為 `google/gemini-4-hydrogen`（鎖定 Google AI Studio Flex、關閉 ZDR；金鑰白名單同步換發）。
- `deepseek/deepseek-v4.1-flash-1017` 保留為 `deepseek/deepseek-v4.1-flash-1214` 的備用，透過 `router_settings.fallbacks` 自動切換。

## 路由改為 ZDR＋ignore 雙重保險

- `z-ai/glm-5.3`、`z-ai/glm-5.3-flash`、`z-ai/glm-5.4`、`deepseek/deepseek-v4.1-flash-1214` 全部以 `provider.zdr: true` 搭配 `provider.ignore`（glm 排除 `z-ai`、deepseek 排除 `deepseek`）限制路由。
- 效果：zdr 只放行零資料留存節點，ignore 再明確排除原廠 slug，雙重確保不走原廠 DeepSeek／Z.AI。
- 實測落點：`glm-5.3 → Wafer`、`glm-5.3-flash → InferenceNet`、`glm-5.4 → Inferact vLLM`、`deepseek-1214 → Inferact vLLM`，Function Calling 全數正常。

## 各 key 現行放行清單

- JR、KZ、YU、River：`z-ai/glm-5.3-flash`、`deepseek/deepseek-v4.1-flash-1214`、`z-ai/glm-5.4`
- Shor：上述三個模型加上 `anthropic/claude-sonnet-5.5`
