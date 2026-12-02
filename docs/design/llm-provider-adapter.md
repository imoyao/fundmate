# LLM Provider 适配层：多上游路由、能力矩阵与错误归类

> 状态：方案已实现（2026-12-02，`feat/llm-provider-adapter`）
> 关联：`agent-tool-context-budget.md`（缓存实测的两个上游）、生产 429 停摆（`glm-5-2` 自 12-01 quota 封顶）

## 1. 问题记录

**发现问题的过程**（2026-12-01 ~ 12-02，实测驱动）：

1. 生产决策档 `ARK_MODEL_AGENT = glm-5-2-260617` 连续 429 `SetLimitExceeded`
   （模型级封顶，非账号级）。12-01 业务日志 2 次 `fail-fast reason=quota`，
   `agent_trace` 最后一条停在 10-26——**一个多月没有成功的决策轮**，
   期间所有 prompt 优化都没在真实链路上跑过。
2. 探针实测发现 `DEEPSEEK_CHAT_API_KEY` 可用（HTTP 200、`json_object` 支持），
   缓存机制干净（同域 91.4% 命中），具备顶替 agent 档的条件。
3. 同时用户路线图要求「用户输入自己的 key 驱动 agent，不能默认用系统的」——
   多上游是必答题，不是可选题。
4. `llm.py` 现状：端点/key/模型/payload 全部写死 ARK，「上游是谁」散落在
   请求构造、失败话术、usage 字段名三处。

**同一概念三种字段名**（实测拿到，不是猜的）：

```
prompt_tokens_details.cached_tokens   ← OpenAI 兼容（方舟）
prompt_cache_hit_tokens               ← DeepSeek 原生
prompt_cache_miss_tokens              ← DeepSeek 原生
```

→ 已由 `usage_stats.cached_tokens` 归一（#3386），本设计不重复处理。

## 2. 设计

### 2.1 能力矩阵（核心裁决，绝不试错）

给 `deepseek-chat` 传 `thinking={'type':'disabled'}`，上游返回 **200 但静默忽略**。
这意味着「传了看报不报错」的探测方式不可行——参数既没生效也没报错。
唯一可靠的形态是显式矩阵：

| 能力 | ARK | DeepSeek |
|---|---|---|
| 图片输入 | ✓（OCR 档硬约束） | ✗ |
| `thinking` 参数 | ✓ | 静默忽略 → **不发** |
| `json_object` | ✓ | ✓（实测 200） |
| 缓存统计 | `prompt_tokens_details.cached_tokens` | `prompt_cache_hit_tokens` |

### 2.2 路由规则（fail-loud，不 fail-open）

```
route(model, agent_default, ark_spec):
  model 为 None（OCR 默认档）或显式模型 → ARK（图片只有 ARK 支持）
  model == agent 档 → 读 AGENT_LLM_PROVIDER（默认 ark，现网零变化）
    'deepseek' 且 DEEPSEEK_CHAT_API_KEY 就绪 → DeepSeek（模型 DEEPSEEK_AGENT_MODEL，默认 deepseek-chat）
    'deepseek' 但缺 key → 直接抛错
```

**为什么缺 key 不静默回落 ARK**：现网 ARK 的 agent 档是已知 429 停摆状态，
配置了 DeepSeek 却悄悄回落，等于把配置错误翻译成「AI 又不能用了」——
故障必须在其真正的成因处报出来。

### 2.3 错误归类（为用户自带 key 预埋）

`classify_error(status)` → 六类，各配中文话术（`USER_MESSAGES`，回归网钉集合相等）：
`401→auth`（DeepSeek 401 的 message 会**回显 key 后 4 位**，日志脱敏属用户 key 里程碑）、
`402→balance`、`429→quota`、`400→bad_request`、`5xx→server`、其余 `other`。
429 的「可重试 vs 立即终止」细分仍在 `retry_policy.classify_429`（认得方舟额度码），
本层只答「用户该看到哪句话」。

### 2.4 接线（净行数 0）

`llm.py` 与 `llm_stream.py` 都在体量基线上（贴合判据要求实测==基线），
接线必须净行数为零：

- `llm.py`：6 行的 key 检查块 → `route` 内部 `ensure_ready`（-6）；
  新增路由 2 行 + payload 裁剪 1 行 + 两处 `spec=spec`（+6）→ **211 行不变**；
  max_func 87→86、max_cc 7→5（感知上游的分支移出，基线已同 PR 收紧）；
- `llm_stream.py`：不在行数基线（NEW_FILE_LIMITS），加 `spec` 参数，
  端点/key 改从 spec 取，缺省回落 ARK 常量（直接调用的既有行为不变）；
- **monkeypatch 语义保留**：既有测试打桩 `llm_mod.ARK_API_KEY` 依然生效——
  `route` 接收 `llm.py` 传入的现成 spec（读的是调用时的模块全局），不在本模块读 ARK 环境。

### 2.5 已知边界（诚实记录）

- **日志未脱敏**：失败日志会打上游响应原文（含 DeepSeek 401 的 key 后 4 位）。
  系统级 key 的后 4 位泄露危害有限，用户 key 阶段必须先落 `_redact` 再上线；
- `AGENT_LLM_PROVIDER` 只在 `route` 读取（每次调用读环境），不支持按用户路由——
  那是用户 key 里程碑的下一刀（`ProviderSpec.api_key` 的来源从 env 换成用户凭证）。

## 3. 验证判据

| # | 判据 | 方式 | 结果 |
|---|---|---|---|
| 1 | 现网行为零变化 | 不设 `AGENT_LLM_PROVIDER`，`route` 返回 ARK + 原模型名 | ✅ `test_default_provider_is_ark` |
| 2 | OCR/显式模型不被路由走 | 图片硬约束 | ✅ `test_ocr_and_explicit_model_stay_on_ark`（**写测试时抓到路由把 None 落进 agent 分支的真 bug**） |
| 3 | 配置缺 key 报错不回落 | deepseek 缺 key → SBException 带字段名 | ✅ `test_deepseek_without_key_fails_loud` |
| 4 | 话术不回归 | ARK key 缺失文案逐字不变 | ✅ `test_ark_without_key_keeps_legacy_message` |
| 5 | thinking 不发给 DeepSeek | `adapt_payload` 矩阵裁决 | ✅ `test_adapt_payload_strips_thinking_only_for_deepseek` |
| 6 | 既有打桩语义不变 | `monkeypatch llm.ARK_API_KEY` 仍生效 | ✅ test_llm_model_wiring / test_llm_backoff 全过 |
| 7 | 体量守卫 | `llm.py` 行数 211 持平，max_func/cc 收紧回写 | ✅ guard + 基线贴合测试通过 |

## 4. 切换生产档的操作

`.env` 加两行（key 已就绪，模型名可用 `DEEPSEEK_AGENT_MODEL` 覆盖）：

```
AGENT_LLM_PROVIDER=deepseek
# DEEPSEEK_AGENT_MODEL=deepseek-chat   # 缺省即 deepseek-chat
```

回切：删掉 `AGENT_LLM_PROVIDER` 或改回 `ark`，无需改代码。
