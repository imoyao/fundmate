# 用户模型选择与 BYOK（OpenRouter 免费档 / 自定义厂商）

> 状态：已实现（`feat/llm-openrouter-byok`，2026-12-19）
> 关联：`llm-provider-adapter.md`、`user-prefs-cloud-sync.md`、决策 D177

## 背景

此前所有对话都消耗平台 ARK / DeepSeek 额度，用户既不能换模型，也不能用自己的 API Key。目标是：

1. 用 OpenRouter 免费模型作为系统备用与默认免费试用档；
2. 用户可在输入区与设置页选择系统默认 / 免费模型 / 自定义模型；
3. 允许用户配置任意 OpenAI 兼容厂商（Base URL + 模型 ID + Key），把模型选择权交还用户；
4. 免费档与 BYOK 不消耗平台 token 预算，但需有每用户边界与安全校验。

## 分层

| 层 | 文件 | 职责 |
|---|---|---|
| OpenRouter 上游 | `services/ai_recognizer/llm_openrouter.py` | 免费目录拉取 / 过滤 / TTL 缓存 / OpenRouter `ProviderSpec` |
| 凭据加密 | `services/ai_recognizer/llm_credentials.py` | Fernet 加解密、Key 掩码、密钥缺失 fail-closed |
| 目录混淆 | `services/ai_recognizer/llm_providers.py` | `ProviderSpec.charge`（`system` / `free` / `user`）；`route` 仅覆盖 agent 档 |
| 每轮选择 | `services/ai_recognizer/llm_selection.py` | contextvar 绑定本轮 provider；OCR / 显式模型档不受影响 |
| 自定义配置与选择 | `services/ai_recognizer/llm_user_config.py` | 配置 CRUD、SSRF 校验、`user_preferences` 选择读写与校验、探查/连通测试 |
| 免费配额 | `services/ai_recognizer/llm_free_quota.py` | `user_usage(feature=agent_free_model)` 每用户每日配额，失败返还 |
| 备用兜底 | `services/ai_recognizer/llm_backup.py` | 仅系统档 agent 调用失败时切 OpenRouter（流式与非流式） |
| API | `domains/agent/llm_config_views.py` | `/api/agent/models/`、`/model-selection/`、`/llm-configs/*` |
| 前端 | `views/agent/useAgentModels.ts`、`AgentModelSelect.vue`、`views/ai-model/*` | 输入区快捷选择 + `/settings/ai-model` 管理页 |

## 安全与边界

- Base URL 只允许 `https`，拒绝 userinfo / query / fragment；DNS 解析后拒绝私网、回环、链路本地、保留地址；请求 `allow_redirects=False`（防 SSRF）。
- 模型 ID 限制为 `[A-Za-z0-9._:/@+-]{1,128}`。
- Key 仅以 Fernet 密文落库（`LLM_CREDENTIAL_KEY` / `LLM_CREDENTIAL_KEY_V<N>`）；缺密钥直接报错，不降级明文。接口只回 `****` + 末 4 位或 `********`，日志不回显明文。
- 用户选择无效 / 配置损坏 / 引用已删除配置时 fail-loud（不静默回落到系统 Key）；设置页目录接口容错返回 `selection_error` 供用户重选。
- 免费档有每用户每日上限（默认 20 次，`AGENT_FREE_DAILY_LIMIT`）；先消费后调用，失败返还。免费档与自定义档跳过全站 token 预算检查，系统档仍检查。
- 备用兜底只对系统档 agent 生效：用户已显式选档时不替换其模型；流式仅在尚未输出任何内容时尝试兜底。

## 接口

均需登录、尾斜杠，响应只返回 Key 掩码：

- `GET /api/agent/models/`：模型目录（当前选择、免费模型与配额、自定义配置、`selection_error`）
- `PUT /api/agent/model-selection/`：校验并保存选择（`system` / `openrouter_free`+`model` / `custom`+`config_id`）
- `GET/POST /api/agent/llm-configs/`、`PUT/DELETE /api/agent/llm-configs/<id>/`
- `POST /api/agent/llm-configs/probe/`：探查厂商 `/models`
- `POST /api/agent/llm-configs/test/`：最小对话连通性测试

## 环境变量

见 `backend/.env.example` 的「OpenRouter 免费档 / 备用 LLM / 用户自定义模型（BYOK）」段：`OPENROUTER_API_KEY`、`OPENROUTER_MODEL`、`OPENROUTER_ENDPOINT`、`OPENROUTER_MODELS_ENDPOINT`、`LLM_BACKUP_ENABLED`、`OPENROUTER_FREE_TTL`、`OPENROUTER_FREE_MIN_CONTEXT`、`OPENROUTER_FREE_ALLOW`、`OPENROUTER_FREE_DENY`、`AGENT_FREE_DAILY_LIMIT`、`LLM_USER_CONFIG_MAX`、`LLM_CREDENTIAL_KEY`、`LLM_CREDENTIAL_KEY_VERSION`。

## 测试

- `tests/services/ai_recognizer/test_llm_byok_openrouter.py`：过滤规则、缓存失效兜底、加密/掩码、SSRF 校验、配置 CRUD、选择解析 fail-loud、路由覆盖边界、备用资格、配额消费/返还。
- `tests/domains/test_agent_llm_config_api.py`：目录、配置/探查/测试、免费档跳过系统预算、失败返还、无效选择不落库。
- 既有 LLM 路由/流式/对话测试保持通过。

## 回滚

- 关闭 `LLM_BACKUP_ENABLED` 即可停用备用兜底；不配置 `OPENROUTER_API_KEY` 时免费目录显示不可用。
- 用户选择保存在 `user_preferences`（键 `agent-model-selection`），清除该键即回系统默认。
- 新表 `user_llm_configs` 仅存用户 BYOK 配置，删除需连同密钥一并清理。
