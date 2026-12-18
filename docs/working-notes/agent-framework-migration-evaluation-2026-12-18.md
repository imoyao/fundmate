# Agent 框架 / FastAPI 迁移评估与框架中立契约（第二次评估）

> 日期：2026-12-18 ｜ 源卡：GitHub imoyao/fundmate#3761（CNB 镜像 `#1721`）｜ 基线：`1b1717b1`（CNB dev）
> 性质：**评估 + 契约定型，不改执行路径**（卡面「本卡不迁」）。
> 关联：D19（不引 LangGraph / 轻量封装）、D115（P&E 最小编排）、
> D174（Skill 体系与框架触发条件，源 #3729）、
> `docs/working-notes/agent-skill-integration-and-framework-evaluation-2026-12-17.md`（§6.5 触发条件原始表）。
> 锚点代码：`backend/app/services/ai_recognizer/framework_contract.py`
> 回归网：`backend/tests/services/ai_recognizer/test_framework_contract.py`（34 条，含 4 个变异探针）

---

## 0. 结论速览

| # | 问题 | 结论 |
|---|---|---|
| 1 | 现在该引 Agent 框架吗？ | **不该**。T1~T5 / S1~S4 **九条触发条件逐条实测全部未命中**（§2）。D19/D115/D174 不变。 |
| 2 | 该迁 FastAPI 吗？ | **不该**，且「因为异步所以必须迁」这个理由**本来就不成立**——SSE 已靠工作线程 + queue 解决（`chat_stream.py:111,142,213`），全仓无 async 路由 / async DB（§4）。 |
| 3 | 不迁的话要固什么？ | **三份框架中立契约**已锚成可判据的代码：消息/轮次信封、工具三键 + 三个隐式锚点、状态白名单 + 快照 + 取消检查点（§5）。 |
| 4 | 哪个契约有真实缺口？ | **只有一处**：`messages` 仍是扁平 `[{user, assistant}]`，卡面点名的 `message_id / parent_id / role / created_at` **一个都没有**（§5.1）。这正是 GitHub #3760「重新生成」的前置。其余契约**已隐式满足**，本轮只把它们显式化。 |
| 5 | 触发后怎么迁？ | 条件触发**不预演**：T1~T5 任一命中 → 另开卡 + 显式重开 D19；优先 LangGraph 局部编排（POC 必须含 provenance），禁止整体重写（D174 已拍板）。 |

---

## 1. 现状核实（全部实测，不沿用上一份报告的推断）

| 维度 | 实测 | 证据 |
|---|---|---|
| Web 框架 | **APIFlask（Flask 3）**，非 FastAPI | `backend/pyproject.toml:9,17`（`apiflask>=3.1.0` / `flask>=3.1.3`）；`pdm.lock` 中 `fastapi` **0 命中**；`app/main.py:122` |
| 数据层 | **同步 SQLAlchemy 2**，无 async session | `pyproject.toml:10`；`app/core/database.py`（`Session` 同步） |
| async 代码 | 全仓 **0** 处 `async def`（`mcp_server.py` 除外，它是独立 stdio 进程） | `grep -rn 'async def' backend/app` |
| WSGI 部署 | gunicorn **单 worker + gthread 8 线程** | `backend/Dockerfile:94-103`；`instance_guard` 进程锁 + SQLite 单写者是硬约束 |
| Flask 耦合面 | 68 个模块 import flask；`request.*` **248** 处、`flask.g` **11** 处、请求钩子 **36** 处 | 迁 ASGI 的真实工作量（§4.2） |
| 路由面 | 33 个 views 文件、**238** 条路由、**55** 个 Blueprint | 决定「迁 ASGI 不是换个 server 就完」 |
| 工具面（运行时实测） | 注册表 **32** 条（自有 18 + 连接器 6 + ETF 8；MCP 白名单 57 懒加载） | `TOOLS_METADATA` 实例长度 32，`_FUNCTION_MAP` 32，集合相等 |
| 工具预算 | 全量清单 **9555 字符**；按域预筛后 2305~4973（省 48%~76%） | `tool_budget.budget_stats()` 实测 |
| Skill | 已落地 **8** 个知识型 Skill（`services/skills/packages/duan-yongping/*`） | `skills_bridge.get_registry().list_enabled()` = 8 |
| 编排主循环 | `agent_loop.py` **968** 行手写循环，无框架依赖 | `guard_service_size.py:660` 基线 968；`pyproject.toml` 无 langgraph/langchain/crewai |
| 评估集 | `tests/agent_eval/cases.yaml` **78** 条 | 上一份报告记 67 条（当时口径），现已增至 78 |

> 与上一份报告（2026-12-17）的差异：那份写「工具 17 个自有 + MCP 42 + 连接器 6」，
> 实测当前是 **18 自有 + 6 连接器 + 8 ETF**（ETF 连接器 2026-12-18 新接，见 `tools_etf.py:32`），
> MCP 白名单从 42 涨到 **57**（`tools_mcp.py:72,259` 含 tzzb 15 个）。
> **数字会漂是正常的**——所以本报告的判据不写死数字，只写「集合相等 / 逐条锚点」。

---

## 2. 触发条件逐条判定（T1~T5 / S1~S4 全部未命中）

判据表在 `framework_contract.TRIGGERS`（D174 拍板的九条，一字不改）。

| 条件 | 判定 | 实测依据 |
|---|---|---|
| **T1 长任务**（跨请求数分钟、可暂停/审批/断点续跑） | ❌ 未命中 | 单轮最长是 `run_agent` 的两阶段（决策 + 叙事）；取消是**轮内**检查点（`cancellation.py:54`），不是跨请求持久化状态机。没有「跑一份报告中间可暂停再续」的需求卡 |
| **T2 多 Agent**（≥2 隔离上下文的专业 Agent 协作） | ❌ 未命中 | 只有一个 `agent_loop`；Skill 层（8 个）是「知识旁路」不是「第二个 Agent」（`services/skills/registry.py`：只依赖 manifest，不依赖编排框架） |
| **T3 规模**（工具 + Skill 超提示预算，需动态发现/检索） | ❌ 未命中 | 全量清单 **9555 字符**，已有三道自研机制：域预筛（省 48%~76%）、能力全景（1538 字符常驻）、按需检索（`catalog_render.py:45`）。**自研检索够用**，尚未出现「找不到该用哪个工具」的失控 |
| **T4 多渠道**（同一 Agent 暴露到多个运行时并统一记忆调度） | ❌ 未命中 | 只有 HTTP 对话 + SSE 流式两条同源出口；MCP Server（`mcp_server.py`）是「工具面复用」，不是「第二个对话渠道」 |
| **T5 审计逐节点解释** | ❌ 未命中 | `agent_trace`（`domains/agent/models.py:87`）每轮一行，含 `intent / tool_name / status / tokens / guard_hits` + `agent_eval.py` / `agent_replay.py` 两条脚本。**逐轮可回放、可归因**已具备，无需状态图 |
| **S1 编排代码压过业务** | ❌ 未命中 | 编排 5 个模块合计 **2020** 行（`agent_loop` 968 / `plan_executor` 478 / `agent_decision` / `narrative_runner` / `chat_stream`），业务服务层 131856 行 ⇒ 占比 ~1.5% |
| **S2 Skill 治理失控** | ❌ 未命中 | **8** 个（阈值 15~20），且有 L0 目录预算 + 准入闸（`guard_skill_packages.py`）+ 注册表 |
| **S3 单任务多角色**（串 5+ Agent/步骤，人工介入点持续增加） | ❌ 未命中 | `plan_executor.MAX_STEPS = 4`（`plan_executor.py:23`），且是单 Agent 单轮内多步，非多 Agent |
| **S4 扩展要改核心** | ❌ 未命中 | 新增工具只加 `tools_<域>.py` + `install_*_tools`（`tools_domain.py:39` 装配清单）；新增 Skill 只加 manifest 包；**两者都不改 `agent_loop`** |

**结论：九条逐条实测未命中，维持自写主循环。** 这是「有判据的未触发」，不是「凭感觉不动」。

---

## 3. 若将来触发：影响面（写在这里，触发时不用重想）

| 触发 | 首先会碰的代码 | 为什么「数据结构全要改」的担心不成立 |
|---|---|---|
| T1 长任务 | 新增编排层（图节点）+ 持久化状态表 | 会话/状态**已落库**（`agent_session.state/messages/summary/key_facts`），快照还原已存在（`cancellation.snapshot_session` 覆盖 5 处）——换编排不等于换数据模型 |
| T2 多 Agent | 子 Agent 上下文隔离（当前共用上下文） | 工具是**纯函数 + 元数据**（`TOOLS_METADATA`），无状态；任何编排层都能直接调 |
| T3 规模 | 工具检索/分层（已有域预筛 + 全景） | 域表与注册表**集合相等**由单测钉住，扩一个工具是加一条数据不是改逻辑 |
| T4 多渠道 | 新增传输层 | `chat_stream` 已是**传输层独立模块**（docstring 三条分工表：编排/叙事/传输）；加渠道 = 新传输，不动前两层 |
| T5 审计 | 逐节点 provenance | `plan_executor.source_line` 已把「数据来源」拼进叙事；`agent_trace` 已逐轮落库——**缺的只是节点粒度，不是从零** |

**一句话**：三份契约（§5）已把这层「将来要换的东西」和「不能换的东西」分开；界是软的，桩是硬的。

---

## 4. FastAPI 迁移的独立评估

### 4.1 「因为异步所以必须迁」为什么**不成立**

| 诉求 | 现状 | 是否需要 FastAPI |
|---|---|---|
| SSE 流式回答 | **已实现**（2026-12-01，D144 块级 SSE）：视图起**工作线程**跑一轮、主线程把队列里的块转成 SSE 帧（`chat_stream.py:111,142,213`） | ❌ 不需要。WSGI + 工作线程 + queue 已解决，且 gthread 8 线程并发 |
| 取消 | 进程内注册表 + turn_id 寻址（`cancellation.py:54`） | ❌ 不需要（与 HTTP 框架无关） |
| 并发 | gunicorn gthread 多线程；SQLite 单写者 + 单 worker 是**硬约束**（`Dockerfile:92`） | ❌ 换 ASGI 不会让 SQLite 并发变好；反而**要多一次「异步下别写同步 DB」的自律** |
| 异步上游 | `llm.py` / `llm_stream.py` 用 `requests` 同步调用 | ❌ 同步调用在工作线程里没问题；要 `httpx.AsyncClient` 才有意义，而那是「要更多并发」时的需求，不是现在 |

**结论**：异步框架解的是「单线程里同时管很多连接等 I/O」的问题。本仓当前是**单用户/小规模、且 DB 本身是单写者** ⇒ 瓶颈不在连接数，而在 SQLite 与上游耗时。**迁移的收益此刻是 0，成本是全栈。**

### 4.2 真要迁：影响面与前置条件（不是「改个 server」）

| 面 | 量 | 迁 ASGI 要做什么 |
|---|---|---|
| 路由 | 238 条 / 33 文件 / 55 Blueprint | Flask → ASGI 路由器（`APIFlask` 的输入校验 / Swagger 要重新找等价物） |
| 请求上下文 | `request.*` **248 处**、`flask.g` **11 处** | `flask.g` → `contextvars`；`request` → ASGI scope/state。**这层最贵**，且散落 68 个文件 |
| 生命周期钩子 | `before/after/teardown_request` **36 处** | teardown 里的会话提交（`teardown_request_session`）要改成 ASGI 中间件 + 依赖注入 |
| 数据层 | 同步 SQLAlchemy（16 个服务用 `get_session()`） | 同步驱动在 async 路由里调用会**阻塞事件循环** ⇒ 要么全改 async 驱动（SQLite 的 async 生态弱），要么继续 `run_in_threadpool`（**那就没解决任何问题**） |
| 测试 | 8 个文件用 `test_client` | Flask 测试客户端 → `httpx.ASGITransport` |

**前置条件（三条同时满足才值得评估）**：

1. **出现并发瓶颈实测证据**——gthread 8 线程打满且有排队（现在没有这数据）；
2. **DB 并发不再被 SQLite 锁死**——至少迁到 Postgres 之类的多写引擎（否则 ASGI 的并发优势被 DB 挡回原形）；
3. **异步生态真有依赖需求**——比如必须接的仍是 async-only 的 SDK（当前 MCP 客户端有同步封装，不构成）。

**不做**（明确边界）：不在本轮、也不在框架触发之前做任何 FastAPI 改动；不为了「以后好迁」提前写兼容层（那是无主债）。

---

## 5. 三份框架中立契约（已落代码，可判据）

落点：`backend/app/services/ai_recognizer/framework_contract.py`（**只放常量 + 判据函数，不改任何执行路径**）。
回归网：`backend/tests/services/ai_recognizer/test_framework_contract.py`（34 passed，含「契约模块不被生产代码 import」一条）。

### 5.1 契约 1：消息 / 轮次 —— **这一份有真实缺口**

| 项 | 现状 | 判据 |
|---|---|---|
| **四态轮信封** | `result` / `clarify` / `error` / `cancelled`——HTTP 与 SSE 的 `turn` 事件**同构** | `ENVELOPE_TYPES`；测试用 AST 从 `agent_loop` 的 **return 字典字面量**反查，改名/加第五种即红 |
| **SSE 事件名** | `meta / block / thinking / turn / error` | `STREAM_EVENT_NAMES` vs `chat_stream.EVENT_*` 逐字对比 |
| **消息四字段** | ❌ **缺失**：`agent_session.messages` 仍是 `[{user, assistant}]`，`message_id / parent_id / role / created_at` **一个都没有** | `MESSAGE_KEYS` + `message_contract_gaps()` **默认返回非空**——它报的就是这个缺口 |

> ⚠️ **这一项是本轮唯一的「真缺口」，且刻意不修**：卡面明写「不做大重构」，而补
> `message_id / parent_id / branch` 是 GitHub #3760「重新生成」的前置（那张卡已开，由它做）。
> 本轮只把它**写进契约并让缺口可见**：等 #3760 补上时 `message_contract_gaps()` 自然返回 `[]`，
> 那就是它该消失的时刻。
> 另：前端已先行一步——`useAgentChat.ts:49,164` 已给消息发本地 id（2026-12-18，PR #3762 之前那次提交），
> 后端 `messages` 列还在旧形状。

### 5.2 契约 2：工具 —— 六项里三项是**隐式**，本轮把它们锚死

现有 `TOOLS_METADATA` 只有 **3** 个键（`name / description / parameters`，32 条实测）。
卡面点名的六项里，另外三项**不是字段而是机制**——把机制当字段查会把 32 条全判违规（假红），
所以本契约的判据是「锚点还在不在」：

| 契约项 | 实现方式 | 锚点（改了即破约） |
|---|---|---|
| `name/description/parameters` | 元数据三键 | `REQUIRED_TOOL_META_KEYS` + 测试查集合相等 + 无重名 |
| **`scope`** | 服务端权威注入（模型传不进）+ 域预筛 | `tools._INTERNAL_CTX_KEYS`（只两个：`visible_ledger_ids` / `user_id`）、`apply_server_context`、`tool_domains.DOMAIN_TOOLS` |
| **`read_only`** | 只读会话（关掉物化）+ 工具模块零 `commit()` | `tool_session.tool_session`、`ToolExecutor`；测试用 **AST** 查 `tools*.py` 里没有 `.commit()` 调用 |
| **`provenance`** | `source_line` 把来源拼进叙事 prompt + `agent_trace` 逐轮落库 | `plan_executor.source_line`、`AgentTrace`；测试查 `narrative_runner` 真的调它 |

**「一份定义喂三处」已成立**：`mcp_adapter.py:24,32` 直接把 `TOOLS_METADATA` 透传成
`types.Tool(input_schema=meta['parameters'])`、`call_tool` 走同一个 `ToolExecutor.run`——
**MCP 与对话循环共用同一份元数据，一个字不改**。未来框架要接，接这一份即可。

### 5.3 契约 3：状态 / 中断 —— 已是显式，本轮补「对表」

| 项 | 现状 | 判据 |
|---|---|---|
| `SessionState` 白名单 | 5 个字段（`goal / missing_params / collected_params / history / loop`），未知字段抛 400 | `SESSION_STATE_KEYS` vs `agent_loop.ALLOWED_KEYS` 集合相等 + 变异探针（塞 `evil` 必须抛） |
| 会话承载列 | `state / messages / summary / key_facts / turn_count` | `SESSION_COLUMNS` ⊆ `AgentSession.__table__.columns` |
| 快照 / 还原 | `snapshot_session` 覆盖 **5** 处；`restore_session` 对称 | `SNAPSHOT_FIELDS` vs 从源码抠的字段集合（少一处即红——**实测变异：删 `key_facts` 后 2 条转红**） |
| 取消 / 检查点 | `request_cancel` / `is_cancelled_since` / `_TurnContext.cancel_checkpoint` / `run_agent(checkpoint=...)` | `STATE_CONTRACT_ANCHORS` 逐条 `getattr` 存在性 |
| provenance 旁路 | `agent_trace` 表（`session_id / turn / intent / status / tokens / guard_hits`） | 列集合断言 |

---

## 6. 判据与验证

- **34 条** `test_framework_contract.py` 全绿（本机实测 `34 passed in 0.86s`）；
- **4 个变异探针**证明不是恒真：删工具必备键 / 工具重名 / 信封加第五种 / 快照少还原一处，**都必须报红**；
- **两条真代码变异实测转红**（不是造字符串）：从 `cancellation.snapshot_session` 删掉 `_copy_json(session.key_facts)` ⇒ **2 failed**；把 `agent_loop` 的 `'type': 'cancelled'` 改成 `'stopped'` ⇒ **1 failed**。验证后已还原（`git diff` 无残留）；
- 相关既有回归网不退化：`test_tool_visibility_scope` / `test_skills_bridge` / `test_tool_budget` 等（`TOOLS_METADATA` / 域表 / 预算口径未改）；
- 体量守卫：新模块 **216** 行、最长函数 22 行、圈复杂度 10（远低于 `guard_service_size.NEW_FILE_LIMITS` 800/120/20 口径）。

---

## 7. 明确不做（边界）

1. **不引任何 Agent 框架依赖**（`pyproject.toml` / `pdm.lock` 零 langgraph/langchain/crewai）；
2. **不动 FastAPI / 不写 ASGI 兼容层**（§4；无实测瓶颈 + SQLite 单写者是前置阻挡）；
3. **不补 `message_id / parent_id`**——那是 GitHub #3760 的前置，本卡只让缺口可见；
4. **不做大重构**（卡面原文）：不给 32 条工具元数据各加 `scope/read_only/provenance` 三个字段（那会把「机制」抄成「字段」，两份真源必然漂）；
5. **不改执行路径**：`framework_contract.py` 不被 `agent_loop` / `tools` import，纯常量 + 判据函数（改它不会改变任何运行时行为）；
6. **不预演触发**：T1~T5 未命中就不提前建 LangGraph POC。

---

## 8. 返回链接

- 原卡（GitHub）：https://github.com/imoyao/fundmate/issues/3761
- 前置卡（消息契约改造）：https://github.com/imoyao/fundmate/issues/3760
- D174（Skill 体系与框架触发条件）：`docs/spec/decisions.md` 2026-12-17 行
- 上一份调研（Skill 体系与框架选型）：`docs/working-notes/agent-skill-integration-and-framework-evaluation-2026-12-17.md`
