# Agent 工具可见性分层（2026-12-18）

## 背景：一次真实事故

用户对账本精灵说「我的华泰经理评分怎么样？」，能力目录把「华泰经理评分」当成可点卡片；
点击后没有参数表单，直接发问句，模型裸调工具、反问用户要 `personalCodes`（华泰内码）。
用户不知道代码从哪来，于是让模型先按姓名搜天天基金拿到 `30189744`，再填进华泰接口——
`30189744` 是**天天基金经理 ID**，华泰 `personalCodes` 是**恒生聚源内码**，两套体系不通，
华泰返回 HTTP 400 `PARAM_INVALID`，被兜底归类为 `internal`，模型用同一错误参数重试 2 次耗尽，
前端显示「这次分析没跑完」。

同一次能力目录里还暴露了本不该给用户看的条目：
- 同花顺投资账本的 `queryClearedPosition`/`queryDayCalendarSummary`/`queryDayProfitSummary`/
  `queryFundAccount`/`queryFundConfirmNav`（查用户私有账本数据的内部工具）；
- 华宝 `fsfund_list_apis`/`fsfund_schema`（供连接器做接口自发现的元工具，非面向用户分析能力）。

根因不是三个独立 bug，而是**同一个缺口**：能力目录把 `TOOLS_METADATA` 全量渲染，
四类工具 spec 与能力 DTO 都没有可见性概念，任何注册进来的工具自动变成用户可点卡片。

## 设计目标

1. **工具可见 ≠ 用户可见**：Agent 能调用的能力，不等于要在能力目录里展示给用户。
2. **单一真源、不维护两套**：可见性声明集中一处，新增工具默认安全，不靠前端手抄。
3. **挡住未来泄漏**：可见性是工具 spec 的字段，新增工具天然纳入机制；敏感工具就近标注，
   守卫测试钉住事故工具的分层结论，防回退。
4. **不把错参数烧成重试**：上游明确拒绝（4xx/业务错误）归参数类，用户文案不再是「已记到日志」。

## 三层可见性

| 层级 | 能力目录展示 | Agent 可见/可调用 | 适用 |
|---|---|---|---|
| `public`（默认） | ✅ 可点卡片 | ✅ | 无外部依赖、用户说得清的自有分析工具；已验证的外部分析能力 |
| `agent_only` | ❌ 不展示 | ✅ 模型可见、可调用 | 查用户私有账本数据的工具（同花顺账本）、需要外部 ID 的业务工具（华泰经理评分/观点） |
| `internal` | ❌ 不展示 | ❌ 模型 prompt 不渲染、执行入口拒绝（注册表仍保留） | 系统/连接器自发现元工具（华宝 `list_apis`/`schema`） |

- `agent_only` 的工具**仍可被 Agent 按用户自然语言调用**（用户问「我的清仓记录」照常查），
  只是不再作为「能力卡」诱导用户主动点——用户拍板：仅隐藏卡片，不禁用调用。
- `internal` 的工具**仍留在注册表与执行器映射**（保持「注册表 → 域表/标签/预算」派生链完整），
  但在「模型 prompt 渲染」与「工具执行入口」两处边界被统一拦截：模型看不到签名、硬报名字也被拒；
  仅供连接器 refresh-meta 等系统路径用。**不在装配期剔除**——那样会切断派生链，且把可见性
  判断散落到各 `install_*`，不成单一真源。

## 为什么真源放代码、不放数据库

用户提出「或在数据库里做记录」。结论：**本期放代码集中声明，不放 DB**，理由：

1. 能力目录的真源是 `TOOLS_METADATA`（代码注册表），可见性是**代码注册属性**，随代码走最一致。
2. `mcp_providers` / `mcp_provider_actions` / `mcp_provider_tools` 三张表服务的是**数据连接页**那条链
   （`GET /api/mcp/providers/`），不是能力目录这条链（`GET /api/agent/capabilities/`）。把可见性塞进
   那三张表既跨链、又要 seed/迁移，反而制造「代码一套 + DB 一套」的双真源——正是要避免的两套维护。
3. 可见性是低频、随代码发布的结构性决策，不是运行期运营数据；没有后台动态改可见性的诉求。
4. DB 留作未来扩展点：若将来真要运营后台动态管控，可在声明模块加「DB 覆盖层」读取，但默认仍以代码为准。

## 单一真源设计：可见性是工具 spec 的字段

真源是**工具自己的定义**，不是一张中央名单，也不是平行声明表。三类外部工具 spec
各自带一个 `visibility` 字段，默认 `PUBLIC`：

```python
class ToolVisibility(str, Enum):
    PUBLIC = 'public'
    AGENT_ONLY = 'agent_only'
    INTERNAL = 'internal'

class McpToolSpec(NamedTuple):
    ...
    visibility: ToolVisibility = ToolVisibility.PUBLIC   # 默认，普通工具不写
class EtfToolSpec(NamedTuple): ...                         # 同款字段
class ConnectorToolSpec(NamedTuple): ...                   # 同款字段

# 敏感工具就在自己的定义处标注，一处完成：
'htbr_manager_image': EtfToolSpec('华泰经理评分', {...}, ToolVisibility.AGENT_ONLY),
'fsfund_list_apis': EtfToolSpec('华宝接口清单', {}, ToolVisibility.INTERNAL),
# tzzb 私账本查询逐条标 AGENT_ONLY（见 tools_mcp_tzzb.py）
```

`tool_visibility.py` 只做**派生与判定**，不维护任何第二份名单：

```python
@lru_cache(maxsize=1)
def _declared():  # 遍历 MCP_TOOLS / ETF_TOOLS / CONNECTOR_TOOLS 读 spec.visibility
    return {name: spec.visibility for ... if spec.visibility is not PUBLIC}

def visibility_of(name): ...        # 未声明（含自有域工具）默认 PUBLIC
def is_catalog_visible(name): ...   # == PUBLIC
def is_agent_visible(name): ...     # != INTERNAL
```

**为什么这样最优雅**（后续维护者零负担）：
- 新增普通工具：什么都不用做，默认 public 自动进目录、可调用；
- 新增敏感工具：只在**它自己的那一行**标 `AGENT_ONLY`/`INTERNAL`，无需去别处登记，
  不存在「中央名单 / 平行表」那种会漂移的第二份数据；
- 判定层自动从 spec 派生，新增工具天然纳入机制。守卫测试钉住「声明里的名字都真实存在」
  与「事故工具分层结论」，防笔误和回退。

消费点（边界过滤，全部从这一个模块读；不在装配期剔除，注册表保持完整）：
1. `capability_catalog.build_capability_catalog`：遍历 `TOOLS_METADATA` 时跳过非 public，
   `agent_only`/`internal` 都不进用户能力目录。
2. `catalog_render.render_catalog` + `render_capability_panorama`：过滤 internal，
   模型 prompt 里既看不到它的签名、也看不到全景标签（agent_only 仍可见可调用）。
3. `ToolExecutor.run`：入口拒绝 `not is_agent_visible(name)`，模型即使绕过 prompt 硬报
   internal 工具名也调不动。
4. 守卫测试（`test_tool_visibility_layer.py`）：断言目录不含 agent_only/internal、internal
   仍在注册表/执行器映射里；声明里的每个名字都真实存在（防笔误/僵尸声明）、事故工具分层结论
   逐条钉住（防回退）；每个 spec 都直接带 visibility 字段（默认 public）。

## 配套修复

### 参数与错误分类（PR 内一并做）

- `tool_errors.classify`：异常文本含 `http 400` / `param_invalid` / `参数校验失败` 等上游明确
  拒绝标记 → 归 `INVALID`（参数类），用户文案「查询参数没对上」，不再是「已记到日志」。
- `agent_loop` 的失败反馈重试保持原样（最多 1 次）：重试轮把 `retry_hint` 拼回 prompt，
  `INVALID` 的提示明确要求模型「修正参数或改为追问用户」，不会让它带着同一个错误参数裸调；
  本次事故的根因（跨源 ID 直填）由上面的可见性隐藏 + 下面的跨源 ID 映射两道解决，不靠增加重试。
- 能力卡点击：`arg_mode=none` 但工具实际有必填参数的，不下发裸问句（随可见性隐藏解决主要场景）。

### 跨源 ID 映射与缓存（独立 PR）

- 新建 `external_id_mapping` 表：`(source, entity_type, source_id) → canonical_id`，带 `fetched_at`。
- 华泰 `fund-resolve`（名称→innerCode）、经理名→华泰 personalCodes 结果落库复用；
  天天基金经理 ID 与华泰内码明确分区，禁止跨源直填。
- 现有硬编码 `INNER_CODE_BY_FUND` 迁为种子/缓存命中，不再裸用天天 ID 填华泰参数。

## 验收

- 能力目录 API 不再返回上述 `agent_only`/`internal` 工具。
- 同花顺账本私有工具仍可被 Agent 按自然语言调用（不禁用）。
- 华宝 `list_apis`/`schema` 仍在注册表，但不进目录、不进模型 prompt、执行入口拒绝（模型不可调用）。
- 用错误参数触发上游 400 时，用户文案为「参数没对上」而非「已记到日志」。
- 新增工具无需去别处登记即可纳入机制：默认 public 自动进目录；敏感的在自己的 spec 上标注即生效。
