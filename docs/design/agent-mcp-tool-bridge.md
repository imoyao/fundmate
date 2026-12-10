# 设计：账本精灵 × MCP 工具桥（agent-mcp-tool-bridge）

> 状态：已评审口径见 PR；分期实现，本文档随 B1 PR 落库。
> 关联：#1121（L1 铁律）、#3529（缺口≠终局 + plan 对齐）、#2488（MCP S1 / R7）、#3326（只信 tools/list inputSchema）。

## 1. 背景与根因（实证）

用户四连问排查（#3529 已修提示词层）暴露的结构性问题：**账本精灵的能力上限被三处人工策展清单封顶**，而 MCP 上游真实工具面远大于此。2026-12-10 实测：

| 层 | 事实 | 证据 |
|---|---|---|
| 且慢上游 `tools/list` | **71 个工具**（含回测/蒙特卡洛/相关性/组合诊断/资讯检索等高价值只读能力） | 探针实测（带系统 Token，stargate.yingmi.com/mcp/v2） |
| 策展上架目录 `provider_catalog.PROVIDER_CATALOG` | 且慢仅 **4 个 action**（连接页展示口径） | `provider_catalog.py:159-194` |
| 能力映射 `providers/qieman._CAPABILITY_TOOLS` | 仅 **4 个能力**（取数侧口径） | `providers/qieman.py:38-43` |
| agent 工具面 | **0 个 MCP 工具**——`ai_recognizer` 对 `services/mcp` 零引用 | grep 实测 |

三套清单各建各的，agent 只能用 17 个自有工具。方向性结论：外部能力不该每家都自研工具，
**MCP 是用户接入外部能力的既定通道，agent 必须能用上它**。

同时 R7 守卫已保证依赖方向合法：`ai_recognizer → services.mcp` 允许（mcp 是共享件，
禁的是反方向 `mcp → 业务包`）。

## 2. 目标 / 非目标

**目标（B1，本 PR）**
1. 真源切换：agent 可见的 MCP 工具以 `mcp_provider_tools` 采样表（tools/list 全量）为准；
   策展目录（`PROVIDER_CATALOG`）回归其本职——连接页 UI 上架口径，两者解耦。
2. `inputSchema` 落库：采样表加列，#3326 教训（只信上游 inputSchema、不信本地白名单假设）落实为持久事实。
3. 白名单准入桥接：首批 ~16 个高价值只读工具进 agent 工具面（动态注册，不手写函数）。
4. 筛选不失真：MCP 工具进域表（新域 `mcp`）+ 能力全景，沿用 fail-open 契约。

**非目标（B2 起，另开卡）**
- ~~定期采样刷新 job~~（**B2 已做**：`connection_check.refresh_catalog` + 每日调度 `SCHEDULER_MCP_CATALOG_*` + `python -m app.tools.mcp_catalog_refresh`）。
- ~~万得 provider 接入桥~~（**B2 已做**：直连三域 wind_stock/wind_fund/wind_index 16 工具；聚合网关域 wind 不接——其数据工具不在 tools/list、无上游 schema，#3326 教训下不暴露，且指数 K 线等需求直连域已覆盖）。
- USER_PRIVATE 作用域工具（需用户凭据在线，B1/B2 只暴露平台公开与公开市场工具）。
- ~~且慢 71 个工具全量准入~~（**B2 扩容 10 个**：组合诊断/风险分析/资产穿透/组合净值/策略风险/热点/关联策略/分红记录/确认日窗口等；仍非全量，渐进）。
- 万得聚合网关域（wind）的网关数据工具（get_index_kline 等）：schema 无上游出处，留 B3 评估（若做需 hand-verified schema 并注明出处）。

## 3. 架构

```
tools/list（上游，71 个）
   │ verify 时采样（connection_check → sync_tools）
   ▼
mcp_provider_tools 表（全量事实：name / description / input_schema）★加列
   │ 懒加载 + TTL 缓存（tools_mcp.py）
   │ ∩ 白名单（tools_mcp.MCP_TOOLS：tool_name → 标签 / scope / 域线索词）
   ▼
TOOLS_METADATA + _FUNCTION_MAP（tools.py 注册表，经 install_domain_tools 装配）
   │ tool_budget 域预筛（新域 'mcp'）+ catalog_render 签名渲染 + 能力全景
   ▼
模型决策轮 → ToolExecutor 派发 → mcp 执行器
   │ provider registry → resolve_token(scope) → transport.call_tool(capability=tool_name)
   ▼
mcp_call_logs 审计（现成）→ 结果截断 → {status, data} 信封回 agent loop
```

### 3.1 为什么「动态具体工具」而不是「一个泛用代理工具」

备选方案是一个 `call_mcp_tool(provider, tool, arguments)` 万能工具。否决理由：
- 模型要自己拼 arguments JSON，参数编造率显著上升（现有管线对 schema 外参数**硬拒绝**，
  这条防编造机制对万能工具失效）；
- 签名式渲染 / 域预筛 / schema 校验 / 服务端上下文注入全部按「每个工具一条元数据」设计，
  万能工具等于绕开整条既有防线。

采用：白名单内每个工具在运行时生成一条与自有工具同形的元数据（name / description /
parameters 从 inputSchema 归一），执行器统一派发到 MCP transport。渲染、校验、预筛、
全景、`[agent.tool]` 日志零改动复用。

### 3.2 inputSchema 落库（迁移）

- `mcp_provider_tools` 加列 `input_schema TEXT NOT NULL DEFAULT '{}'`；
- `sync_tools` 写入 `inputSchema` 原文（JSON 字符串，不解析改造——解析归消费方）；
- 迁移进 `app/core/migrations_mcp.py`（`migrations.py` 冻结，纪律既有）；
- 兼容：旧采样行 `input_schema='{}'` → 该工具不入 agent 工具面（schema 未知 = 不暴露，
  宁缺勿编），下次 verify 全量对齐后自然补齐。

### 3.3 白名单治理（tools_mcp.MCP_TOOLS）

**默认不暴露，白名单准入**。71 个工具里有明确不该给模型的（`RenderHtmlToPdf` /
`RenderEchart`——滥用面）与产品线专用分析接口（`AnalyzeIncomeExpense` 等——数据来自
表单而非查询）。白名单条目四元组：

```python
MCP_TOOLS: Dict[str, McpToolSpec] = {
    # 上游工具名 → (provider, 短标签(进全景), DataScope, 摘要)
    'SearchFunds':      McpToolSpec('qieman', '基金搜索(名称→代码)', DataScope.PLATFORM_PUBLIC, ...),
    'GetFundsBackTest': McpToolSpec('qieman', '组合回测',        DataScope.PLATFORM_PUBLIC, ...),
    ...
}
```

- scope 声明在白名单（B1 全部 `PLATFORM_PUBLIC`）；`resolve_token` 按 scope 取系统 Token，
  未配置 → `McpTokenMissing` → 工具不注册（响亮失败原则与 `scope_of` 注释一致：不悄悄烧额度）。
- provider 维度校验：白名单声明的 provider 必须已注册，否则启动期即红（测试钉住）。
- 增删白名单只改 `tools_mcp.py` 一处；域表与全景派生自它（与 `tool_domains.TOOL_LABELS`
  的「集中一处」纪律同构）。

**B1 首批准入（16 个，全部 PLATFORM_PUBLIC）**：`SearchFunds`、`GuessFundCode`、
`BatchGetFundsDetail`、`BatchGetFundPerformance`、`BatchGetFundNavHistory`、
`GetFundDiagnosis`、`GetFundsBackTest`、`MonteCarloSimulate`、`AnalyzePortfolioRisk`、
`GetFundsCorrelation`、`GetAssetAllocation`、`GetAssetAllocationPlan`、
`SearchFinancialNews`、`SearchManagerViewpoint`、`GetStrategyAdjustments`、
`GetStrategyBenchmark`。

### 3.4 域与筛选（tool_domains.py）

- 新域 `'mcp'`：`DOMAIN_TOOLS['mcp'] = tuple(MCP_TOOLS)`（派生，不手抄第二份名单）。
- 线索正则**窄而准**（模块头既有纪律）：`回测|蒙特卡洛|相关性|组合诊断|基金诊断|资讯|新闻|观点|资产配置方案`
  等只在问 MCP 类能力时出现的词；刻意不含「基金/收益」这类高频词——MCP 域工具多
  （16 个），误命中会把整个域装进来，省不了几个 token 还挤占其它域。
- 漏判兜底：fail-open 全量 + 能力全景（全景进 `PANORAMA_ORDER` 新段「投研增强(MCP)」）。
- 集合相等守卫适配：现有「注册表 == 域表集合」测试改为「自有工具集合 == 原域表 ∪
  （MCP 白名单 ∩ 已注册）」——采样表为空（测试环境常态）时 MCP 部分为空集，测试仍确定。

### 3.5 执行器（tools_mcp._run_mcp_tool）

- 传输实例按 provider 缓存（会话复用，且慢无状态网关实测已兼容）；
- `call_tool(tool_name, args, token=…, capability=tool_name, scope=…)`：
  传 capability 即落 `mcp_call_logs` 审计（现成机制，零新代码）；
- 结果截断：返回文本 > 8000 字符时截断并附 `[截断，完整结果 N 字符]` 标注
  （净值历史一次 2250 行，不截断会撑爆叙事轮上下文）；
- 异常归一：`McpError` 家族 → `{status:'error', msg:用户可读}`（error-as-observation，
  上层 agent loop 既有重试纪律接管）；**MCP 工具执行路径零 DB 写**（审计表的写入在
  `record_call` 内部走独立短会话），不碰请求级事务、不需要 checkpoint 让锁；
- 无 `get_session`：不进写路径判据（#3516）天然满足。

### 3.6 装载时机与缓存

- 懒加载：首次 `install_mcp_tools` 调用时读采样表，模块级缓存（元数据 + 预渲染签名串），
  TTL 600s；表空/Token 缺 → 本轮零 MCP 工具（**不是故障**，与「可选组件不影响主流程」口径一致）。
- `_FULL_CATALOG`（tool_budget 预渲染常量）拆成「自有工具预渲染 + MCP 段动态拼接」：
  全量口径 = 两者之和，MCP 段随缓存刷新；fail-open 的「逐字一致」判据按轮内口径成立
  （同一轮内预筛前后 MCP 段相同）。

## 4. 安全与合规边界

| 风险 | 措施 |
|---|---|
| 写接口误调 | 白名单只收只读查询/计算类工具；准入逐条过目（B1 清单见 §3.3） |
| 数据作用域 | scope 声明在白名单；Token 缺失 = 工具不注册，不静默降级 |
| 参数编造 | 复用 `_validate_params`：schema 外参数硬拒绝（#1121 P1 机制原样生效） |
| 返回体爆炸 | 8000 字符截断 + 标注 |
| 审计缺失 | `capability` 传参 → `mcp_call_logs` 自动落库（含失败） |
| 依赖方向 | R7 已绿：`ai_recognizer → mcp` 合法 |

## 5. 回滚

- 白名单清空 = MCP 工具零暴露，自有工具行为不变（注册表回到 17 个）；
- 新列 `input_schema` 带默认值，旧行为不受影响；采样逻辑改动向前兼容（多写一列）；
- 域表新域不命中任何既有线索，旧提问的预筛结果逐字不变。

## 6. 验收判据

1. 新增测试先红后绿（旧代码下白名单域测试必败）；
2. 集合相等守卫（自有 + MCP∩已注册 == 域表全集）通过；
3. `guard_service_size` 基线登记新文件后全绿；
4. `ruff check` + `ruff format --check` 双绿；
5. 真 MCP 调用至少一条冒烟（带系统 Token 实调 `SearchFunds`，断言审计行落库）；
6. 真机走查（B1 合入后）：四连问里「协鑫集成 vs 行业」类问题，agent 能主动调 MCP 工具取证。
