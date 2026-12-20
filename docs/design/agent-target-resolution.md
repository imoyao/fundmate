# Agent 目标解析层：参数槽分类、名称/代码互认与候选回流

> 状态：P1 已实现（`feat/agent-target-resolution`）；P2/P3 未做
> 适用范围：账本精灵**全部**工具（自有 / 天天基金连接器 / MCP / ETF）+ 能力卡与输入框交互
> 单一真源：`backend/app/services/ai_recognizer/param_slots.py`（槽位分类）+
> `backend/app/services/ai_recognizer/target_resolver.py`（解析实现）+
> `backend/app/services/ai_recognizer/tools_resolve.py`（模型侧 `resolve_target`）

---

## 1 现象：三个断点串成同一条链

用户原话：「点了工具被输入框拦住，它要我输六位编码。用户记得住名称，记不住编码。」

实测（2026-12-20，dev `0c26a1423`）三处断点各自独立成立：

| # | 断点 | 位置 | 实测后果 |
|---|---|---|---|
| 1 | 就地填参只认 6 位码 | `AgentCapabilityCard.vue:126-131`（`isValidSymbol`）、`capabilityModel.ts:75-78`（`/^\d{6}$/` 或 `MGR_\w+`） | 输入「易方达蓝筹」→ 「问」按钮禁用 → **问句根本发不出去** |
| 2 | 能力目录把「任何非空必填参数」都当标的 | `capability_catalog.py:193-203`（`_arg_mode`） | `query_macro_indicator`（required=`question`）、`ttfund_search`（`query`+`search_type`）、MCP 里 18 个 required=`question` 的工具，卡片一律显示「6 位基金代码，如 110011」 |
| 3 | 执行层没有标的解析，模型也没有解析手段 | `tool_arg_normalizer.py:39-41` 只覆盖指数三件套；`tools.py:617-635` 缺参直接报错；`tool_errors.py:66-70` 只教模型「改参数或追问」；`agent_loop.py:644-649` 决策 prompt 第 ② 条直接让模型 `ask_clarification` | 模型手里有名称也**不会**去找「用名称换代码」的能力，只能回头问用户要编码 |

第 3 点是用户点名的那个感受：「模型完全要依靠用户去给它所有答案」。
它不是模型笨——是我们**没给它任何解析标的的工具**，且 prompt 明写让它缺参就追问。

### 1.1 用户举的那个「废掉的工具」

`get_manager_tenure_returns`（`tools_fund.py:488-506`）required=`fund_code`，
`manager_name` 是**可选**参数。也就是说：想按「张坤管理过的基金收益」提问，
必须先知道基金代码——而用户知道的是经理姓名。反向能力（姓名 → 其管理的基金）
在本地库里**没有任何入口**。这不是单个工具缺参数，是同一条链上没人为「目标」做解析。

---

## 2 根因：把「标的解析」当成了每个工具自己的事

四种角色各自假设「调用方手里已经是规范代码」：

```
用户/模型 ──name──▶ [输入框 只认 6 位码] ──code──▶ [工具 _validate_params] ──code──▶ 上游
                    ▲ 没有换码入口            ▲ 不换码                 ▲ 不换码
```

于是每新增一个工具（或上游改一次 schema），就多一处需要人工对齐的匹配逻辑——
这正是用户说「我没办法一个一个去试每个工具到底要什么参数」的地方。

**结论：解析必须上收到一层，按「参数是什么东西」而不是「哪个工具要什么」来做。**

---

## 3 规模实测：为什么参数名映射可维护、逐工具匹配不可维护

| 数据面 | 规模（2026-12-20 实测） | 取得方式 |
|---|---|---|
| 自有/连接器/ETF 工具 | 34 个，required 参数名 8 个 | `TOOLS_METADATA` 直读 |
| MCP 上游采样 schema | 114 个工具，**65 个**不同 required 参数名 | 本地 `mcp_provider_tools` 表（`input_schema` 原文） |

65 个 required 参数名按语义分组后，只有四类：

| 类别 | 实测参数名（出现次数） | 是否可本地解析 |
|---|---|---|
| **标的（用户说得清）** | `fund_code`(4) `fund_codes`(1) `fund_id`(2) `fcode`(1) `fundCode`(17) `fundCodes`(8) `fundCodeList`(6) `fundList`(4) `windcode`(9) `stockCode`(1) `stockCodes`(1) `manager_id`/`managerName`/`manager_name` | ✅ 本地库有基金/经理/证券/指数名录 |
| **上游内部 id（用户说不清）** | `fundKey`(8) `rzrqFundKey`(8) `manualId`(8) `custId`(8) `poCode`(2) `assetPlanId`(1) | ❌ 只能靠**同源**搜索工具换，本地无从推断 |
| **自由文本** | `question`(19) `query`(3) `keyword`(7) `fundNameOrCode`(1) `fundName`(1) | 不需要解析，需要**正确的输入控件** |
| **非目标**（日期 / 分页 / 数值 / 枚举） | `begin_date` `end_date` `page` `count` `operator` `thresholdList` `totalAssets` … | 不参与 |

⇒ **映射表的键是「参数名」，尺寸是 ~13 个目标名 + ~5 个 id 名**，
与工具数量（148）解耦。新增工具只要参数名落在既有族里，自动获得解析能力；
落在族外由守卫（§5）在 CI 里当场报出来，不靠人肉排查。

---

## 4 机制

一句话：**给每个参数声明「它是什么东西」（槽位），由一层统一解析；
解析不了就把候选回给模型和用户，而不是把人挡在输入框外。**

```
                    ┌──────────── target_resolver（唯一实现，只读）────────────┐
用户输入 name ──▶ UI 搜索框 ──┐                                              │
模型 query   ──▶ resolve_target 工具 ──┼──▶ resolve_slot(kind, query) ──▶ exact/unique/ambiguous/none
模型 tool_params ──▶ 执行前槽位规范化 ┘                                              │
                                                ambiguous ──▶ needs_choice(candidates) ──▶ UI chips / 模型重选
                                                none      ──▶ not_found + 提示可用解析工具
```

### 4.1 数据层：`target_resolver`

```python
resolve_slot(kind, query, *, db, ctx) -> Resolution
# Resolution = {kind, query, status, candidates:[{code, name, kind, note}], via}
# status ∈ exact | unique | ambiguous | none
```

- **kind 枚举**：`fund` / `manager` / `index` / `stock` / `advisor`（组合）/ `opaque`（上游内部 id）
- **复用既有实现**，不重写查询：
  - `fund`：`FundService.search_funds`（代码 / 名称 / 拼音缩写，已在 `tools` 之外的生产路径上跑）
  - `manager`：`Manager` 名录（`/api/funds/managers/search/` 同款）
  - `index`：`IndexCatalog` + `ChannelLink(index_etf)`（`tool_arg_normalizer` 已有）
  - `stock`：`Security` 名录
- **两跳（解决用户举的经理场景）**：`fund` 槽收到人名时，先按经理解析，
  再取该经理管理的基金作为候选；`manager` 槽收到基金名/代码时，返回该基金历任经理。
  `via='manager'` 留痕，让模型知道「用户说的是人，候选是基金」。
- **上下文优先**（歧义收敛）：候选 ∩（当前持仓 ∪ 自选）唯一命中 → `unique`，
  并在 `note` 标注「来自你的持仓」；仍多候选 → `ambiguous`。
- 只读、无写入；单轮内按 (kind, query) 记忆化。

### 4.2 槽位声明：`param_slots.PARAM_SLOTS`（唯一一张表）

实现后的实际内容（节选，完整表在文件里）：

```python
PARAM_SLOTS = {
  'fund_code': 'fund', 'fund_codes': 'fund', 'fund_id': 'fund', 'fundId': 'fund',
  'fcode': 'fund', 'fundCode': 'fund', 'fundCodes': 'fund',
  'fundCodeList': 'fund', 'fundList': 'fund', 'symbol': 'fund',
  'code': 'advisor',
  'manager_id': 'manager', 'manager_name': 'manager', 'managerName': 'manager', 'mgr_code': 'manager',
  'stockCode': 'stock', 'stockCodes': 'stock',
  'fundKey': 'opaque', 'rzrqFundKey': 'opaque', 'custId': 'opaque', 'manualId': 'opaque',
  'poCode': 'opaque', 'poCodes': 'opaque', 'assetPlanId': 'opaque',
  'personalCodes': 'opaque', 'typeCodes': 'opaque',
}
FREE_TEXT_PARAMS = {'question', 'query', 'keyword', 'fundNameOrCode', 'fund_name', 'fundName'}
NON_TARGET_PARAMS = {…日期/分页/数值/枚举/注入字段…}
OWNED_BY_INDEX_NORMALIZER = {'windcode'}   # 指数专用规范化器接管，避免两条改写链互覆
```

纪律：**只改这一张表，不改任何工具**；新增工具若引入未登记的必填 string 参数，CI 判红（§5）。


### 4.3 接入点 A：工具执行前（`ToolExecutor`，与 `time_scope` / `arg_normalizer` 并列）

位置在 `tools.py:655-661`（`apply_server_context` → `time_scope` → `arg_normalizer` → `_validate_params`），
新增 `param_slots.normalize(name, merged)`：

| 解析结果 | 执行层动作 | 模型看到的 payload |
|---|---|---|
| `exact`（已是规范代码） | 原样透传，**不产生 note** | 与改造前逐键相同（`_arg_norm` 不出现） |
| `unique` | 替换为该代码（数组逐项替换） | `_slot_norm` → `_arg_norm.slots[]` 记 `resolved` + `via` |
| `ambiguous` | **不调上游**，抛 `NeedsChoice` | `status:'needs_choice'`, `candidates:[{code,name}]` |
| `none`（本地查不到） | **原样放行** | `_arg_norm.slots[]` 记 `unresolved` |
| `manager` / `opaque` | **永不改值** | `slots[]` 记 `passthrough`（opaque 附一句提示） |

实现上的两条关键取舍（都是实测逼出来的）：

1. **`none` 放行而不是报错**：`ttfund_nav_history.fund_id` 的 description 明写「基金代码或基金名称」，
   本地名录没同步到的新基金一律改名会把「本来能跑通的调用」变成红。放行后上游按名称自己解，
   解不出来再由模型走 `resolve_target`。
2. **经理与上游内部 id 一律不代填**：各平台经理 ID 互不相通（华泰 `personalCodes` 是恒生聚源内码、
   天天基金是自己的 manager_id，串用实测 HTTP 400），所以 `manager` 只用于展示与两跳检索。

- **不猜**：多个候选中不做「第一个就是它」的替换。A/C 份额尤其不合并（费率与净值不同）。
- `needs_choice` 计入「工具未成功」，但**重试只给模型一次机会**：`retry_hint` 明确要求
  「先用更完整名称调 resolve_target，或把候选列给用户」，重试用尽后由
  `tool_errors.final_text` 直接把候选念给用户（P1 无 chips，后端文案兜住）。


### 4.4 接入点 B：模型侧的 `resolve_target` 工具（常驻）

- 元数据：`resolve_target(query: string, kind?: fund|manager|index|stock)`
  ——kind 省略时按「基金 → 指数 → 证券 → 经理」顺序探测。
- 进 `CORE_TOOLS`（`tool_domains.py`）：**任何提问都可见**——这是「模型不知道
  自己有哪些能力」的正解，不靠域预筛碰运气；同时声明 `agent_only`
  （`tools_resolve.RESOLVE_TOOLS`），不作为用户能力卡出现。
- `TOOL_LABELS` 补一行（全景自动带上，`catalog_render` 派生）。
- 决策 prompt（`agent_loop.py` 的「判断顺序」）把 ② 改成：
  > 缺关键参数（标的/时间）：给了名称就先 resolve_target 换代码、不要索要编码；
  > 确实没说是哪只才 ask_clarification 并列 missing_params。
- 缺参错误文案按槽位改写（`_validate_params` → `tool_arg_normalizer.missing_message`，
  经后者转发 `param_slots.missing_message`：`tools.py` 行数被体量基线冻结，不能再加 import）。
- `tool_errors.retry_hint` 增加 `needs_choice` 分支；新增 `final_text(result)`
  作为「重试用尽」的用户可见出口（多候选时列出候选项，而不是「这次分析没跑完」）。

### 4.5 接入点 C：UI

P1 只做「解除拦截 + 控件随槽位变」，**不做下拉联想**（P2）：

- **能力卡就地填参**：`inline` = 标的搜索框（名称或代码都收，`maxlength` 12 → 60）；
  `text` = 普通输入框，占位取后端给的参数说明，用户输入原文即问句。
- **不再用正则拦发送**：`canSend` 只要求非空。旧实现「输入名称 → 按钮禁用」
  是最贵的一处缺陷：用户被自己的输入挡在门外，且与后端解析能力完全脱节。
- **控件类型由 `arg_schema.params[0].kind` 决定**：`fund` → 「基金名称或代码」、
  `manager` → 「基金经理姓名或代码」、`opaque` → 「上游内部编号…」，`text` → 参数说明。
  这直接修掉「宏观工具被要求输 6 位基金代码」。
- `arg_schema` 新形状并保留 `symbol` 兼容；`text` 是新增的 `arg_mode`。
- P2：autocomplete 下拉（`GET /api/agent/targets/`）、对话内候选 chips、最近使用标的。

---

## 5 守卫：把「无法一一排查」变成 CI 可枚举

`scripts/guard_tool_param_slots.py`（并入 `ci.yml` 的 **backend** job——它要 import 应用包，
不能放只装了 node 的 `scripts_test`）：

1. 枚举工具 schema：静态 `TOOLS_METADATA`；MCP 采样表（`mcp_provider_tools`）用 `--with-mcp`。
2. 判据：每个 **required** 的 `string` / `array` 参数，必须能在
   `PARAM_SLOTS ∪ FREE_TEXT_PARAMS ∪ NON_TARGET_PARAMS ∪ OWNED_BY_INDEX_NORMALIZER`
   中找到归属；找不到即红并逐条打印 `工具名.参数名`。
3. **分类表被清空 ⇒ 红**（R3）：表空了以后 R1 会「全绿」，那是假绿。
4. **拿不到 MCP 采样表 ≠ 通过**：`--with-mcp` 读不到库时退 2 并声明「结论不完整」；
   CI 只跑静态那一半，输出里显式写「本轮覆盖不含 MCP 采样表」。
5. 可选参数只计数不判红（判了会天天误伤，最后没人看）。

**首轮实跑的两个数（2026-12-20）**：

| 覆盖面 | 必填参数 | 未分类 |
|---|---|---|
| 静态工具（34 个） | 15 | 0（补完分类表后） |
| MCP 采样（114 个 schema） | 160 | **先捞出 4 个真实缺口**：`fundId` / `startDate` / `endDate` / `stockCode` |

那 4 个就是「人肉排查漏掉的那一批」的实证：`fundId` 与 `stockCode` 是 `fundId`/`stockCode`
驼峰变体没进表、`startDate`/`endDate` 是驼峰日期没登记为非目标。补完后 160/160 全分类。

回归网：`backend/tests/scripts/test_guard_tool_param_slots.py`——6 条，其中 **4 条是变异探针**
（未分类必填参数必须红 / 已分类不得误报 / 可选参数只计数 / 清空分类表必须红 /
`--with-mcp` 读不到库必须退 2）。

---

## 6 验收（可测，已落地）

| 用例 | 判据（测试文件） |
|---|---|
| 名称 → 代码（唯一） | 上游收到的是代码、`slots[0].status='resolved'`（`test_target_resolution_wiring.py`） |
| 名称 → 多候选 | 返回 `needs_choice` 且**上游零调用**（同上，用调用计数证明） |
| 本地查不到 | 原样放行 + `unresolved`（同上） |
| 经理名 → 基金候选 | `via='manager'`，候选是该经理管理的基金（`test_target_resolver.py`） |
| 经理/上游内部 id | `manager_name`、`fundKey` 永不改写（`test_param_slots.py` + wiring） |
| 自由文本参数 | `question` 原样透传、无 note（wiring） |
| 卡片控件 | 基金工具 `inline` + `kind=fund`；宏观/搜索类 `text`（`test_capability_catalog.py`） |
| 解除拦截 | 输入名称 `canSend=true`（`capabilityModel.spec.ts`） |
| 模型侧工具 | `resolve_target` ∈ `CORE_TOOLS`、`agent_only`、不出现在能力目录（`test_tool_budget.py` / `test_tool_visibility_layer.py`） |
| 候选念给用户 | 重试用尽后 `final_text` 列出候选代码（`test_tool_errors.py`） |
| 分类覆盖 | 静态 15/15、MCP 160/160（`guard_tool_param_slots.py`） |

命令：

```
cd backend && python -m pytest tests/services/ai_recognizer tests/scripts/test_guard_tool_param_slots.py -p no:xdist -q
python scripts/guard_tool_param_slots.py                 # CI 口径（静态）
python scripts/guard_tool_param_slots.py --with-mcp      # 本地口径（含 MCP 采样表）
cd frontend && pnpm test:unit src/views/agent            # capabilityModel 纯逻辑
```


---

## 7 分期

- **P1（本次已实现）**：`param_slots` + `target_resolver` + 执行前规范化 + `resolve_target` 常驻
  + 缺参文案 + `arg_schema` 扩字段（`inline`/`text`）+ 卡片解除正则拦截 + 分类守卫。
- **P2（体验）**：autocomplete 下拉（`GET /api/agent/targets/`）、对话内候选 chips、最近使用标的。
- **P3（上游内部 id）**：按 provider 派生「同源搜索工具」映射（`tzzb` / `qieman` / `wind`），
  `opaque` 槽直接给出可执行的下一步。

---

## 8 边界与风险

| 风险 | 处置 |
|---|---|
| 本地名录不全（新基金 / 新经理未同步） | `none` 状态**不阻断**：原样放行，上游可能本来就收名称；模型再用 `resolve_target` 兜底 |
| A/C 份额误选 | 永不自动合并；上下文（持仓 ∪ 自选）唯一才自动用 |
| 名称撞车（同名不同基金） | `ambiguous` + 候选，不替换 |
| 解析拖慢工具 | 只读、按参数触发（规范代码零查询）、一次调用最多开一个会话 |
| 模型不按新 prompt 用 `resolve_target` | 执行前规范化是**兜底**，不依赖模型自觉；两者都失效才回到追问 |
| 读错库（最容易白干的一处） | 解析必须走 **market 域会话**（`database.market_session()`）：基金/经理/指数/证券名录都在 market 域，用 `tool_session()` 在双库模式下会「查得到但一条都没有」，症状与「本地确实没有」完全一样（测试实测踩中） |
| 回滚 | 三个接入点各自独立：删 `param_slots.normalize` 调用 / 摘 `resolve_target` / 还原卡片输入，互不依赖 |

### 8.1 成本

- 每个工具调用：规范代码 → **零额外查询**；非规范值 → 一次 market 只读会话（≤3 条 SQL）。
- prompt：`resolve_target` 常驻，工具清单多一行签名（约 90 字符）+ 全景多一个短标签。
- 体量：`tools.py` 与 `agent_loop.py` 被 `guard_service_size` 冻结，实施时**净增 0 行**
  （新逻辑全部落在新模块；装配走 `tools_domain`；`agent_loop` 的 prompt 与文案原地改）。

