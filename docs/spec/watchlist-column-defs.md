---
title: 自选表格 columnDefs 数据驱动设计（watchlist-column-defs）
---

# 自选表格 columnDefs 数据驱动设计（watchlist-column-defs）

> 对应 issue：#995（前置），并为 #990（Sparkline）、#992（拖拽排序）、#993（表头自定义）提供干净地基。
> 关联 umbrella：#1022。接口源约束见 `realtime-data-sources.md`。
> **2026-11-05 修订**：#2640 的「当日盈亏」拆成「今日估算 / 昨日盈亏」两列，口径与列宽预算见 §10；本文 §3、§9 的清单 / 判据已同步。

## 0. 现状与问题

`frontend/src/views/asset/watchlist/index.vue` 当前用 **21 个硬编码 `<el-table-column>`**（约 382–673 行），存在：

1. **新增字段 = 改大文件**：每加一列要直接编辑 2000+ 行组件，风险高、易冲突（尤其与 #980 重构并行时）。
2. **实时数据耦合在模板里**：列模板内联 `v-if="realtimeEnabled && getValuationItem(row.symbol)"` 双分支渲染（见"最新价""涨跌幅"两列），无法被 #990/#993 复用。
3. **排序逻辑散落**：`sortName` / `sortNum('current_price')` / `sortAddedReturn` 等内联 `:sort-method`，无集中注册。
4. **无列配置概念**：#993 表头自定义（显隐/排序/宽度）和 #992 拖拽排序缺乏数据载体。

目标：**把"列"抽象为可配置的数据结构（columnDefs），模板改为 `v-for` 渲染**，新增字段只改数据、不碰大组件。

## 1. 设计原则（来自 AGENTS.md 架构原则）

- **最简方案**：只抽象"列定义 + 渲染分发"，不引入表格状态管理库、不重写 valuation 链路。
- **复用既有**：实时数据继续走 `useRealtimeQuotes` → `valuationEngine` → `realtimeDataSources`，columnDefs 只消费 `getValuationItem` 结果，**不得**在 columnDefs 内新开 JSONP 通道。
- **不破坏 #980**：本设计为**独立新增模块**，渐进替换硬编码列，过渡期内新旧可共存，不要求一次到位。
- **长期可维护**：列定义集中在单一文件，新增字段的 PR 只动该文件 + 对应 renderer。

## 2. 数据模型（ColumnDef）

新建 `frontend/src/views/asset/watchlist/columnDefs.ts`：

```ts
export type ColumnRenderer =
  | "product"      // 代码/名称 + 标签（现有 ProductDisplay + tag chips）
  | "date"         // 格式化日期（formatDate）
  | "money"        // MoneyDisplay（精度按 asset_type）
  | "riseFall"     // RiseFallText（涨跌幅，支持实时覆盖）
  | "qty"          // 持有数量 + 单位（份/股）
  | "moneyRatio"   // MoneyWithRatio（金额 + 比率）
  | "sparkline"    // #990：迷你走势（renderer 待定，预留插槽）
  | "actions";     // 操作列（circle 按钮）

export interface ColumnDef {
  key: string;            // 唯一键，如 "current_price"
  label: string;          // 表头文案
  renderer: ColumnRenderer;
  width?: number;
  minWidth?: number;
  align?: "left" | "center" | "right";
  fixed?: "left" | "right";
  sortable?: boolean;
  sortMethod?: (a: WatchlistRow, b: WatchlistRow) => number;
  // 实时覆盖：开启实时估值且存在估值项时，用该字段的实时值替换静态值
  realtimeField?: "currentPrice" | "changePct";
  // #993 预留：用户是否可隐藏
  hideable?: boolean;
  // #992 预留：是否参与拖拽排序（列顺序）
  draggable?: boolean;
  // 渲染器所需额外参数（如 money 的 precision 来源）
  props?: Record<string, unknown>;
}
```

> `WatchlistRow` = 现有表格 `row` 类型（含 `symbol / asset_type / current_price / prev_close / change_pct / holding_quantity / position_market_value / created_at / tag_ids / is_pinned / favorite` 等）。
> `derived` 的现行联合类型是 `"addedReturn" | "marketValue" | "todayEstimate" | "yesterdayPnl"`（2026-11-05 拆列后），见 §10。

## 3. 列定义清单（首批；2026-11-05 拆列后的现行口径）

| key | label | renderer | 备注 |
|---|---|---|---|
| `_selection` | （多选） | 内置 selection | `v-if="batchMode"` |
| `product` | 代码/名称 | product | fixed left，含标签 chips（原独立 `_marker` 列已于 2026-09-04 删除：置顶/关注图标内联进本列名称前） |
| `created_at` | 添加自选日 | date | sortStr；**#2640 起默认隐藏**（当时腾宽度给新增的「当日盈亏」；2026-11-05 拆列后不再适用「进一出一」，见 §10） |
| `current_price` | 最新价 | money | **realtimeField: currentPrice**（实时覆盖静态） |
| `change_pct` | 涨跌幅 | ~~riseFall~~ | **已删除（#2641）**：当时与「当日盈亏」的百分比行是同一个数（`(现价−昨收)/昨收`），并排摆着等于画两遍；排序能力由 `day_pnl` 的 `sortBy: change_pct` 接住。⚠️ 这两条理由**已被 2026-11-05 拆列覆盖**：拆列后「今日估算」是盘中估值涨跌幅、「昨日盈亏」是已确认涨跌幅，二者与 `change_pct` 都不再是「同一个数」，见 §10 |
| `holding_quantity` | 持有数量 | qty | 单位按 venue |
| `position_market_value` | 持仓市值 | moneyRatio | ratio = marketValueRatio；**sortMetrics（金额 / 占比）**，见 §9 |
| `added_return` | 添加后涨幅 | moneyRatio | sortAddedReturn |
| `holding_pnl` | 持仓收益 | moneyRatio | auto-color；**sortMetrics（金额 / 收益率）**，见 §9 |
| `day_pnl` | **当日盈亏** | moneyRatio | **2026-11-05 由「当日盈亏」拆列、2026-11-06 升级为「真实值优先、估值兜底」**：`derived: todayEstimate`，口径见 §10 与 `views/asset/watchlist/dayPnl.ts`；只在 `quote.source === "realtime"` 时有值，**仅估值态**带「估」徽章 + 免责 tooltip（已确认真实值 / 无值不挂）；**客户端整组排序**（金额 / 涨幅两口径，见 §9；不设 `sortBy`） |
| `yesterday_pnl` | **昨日盈亏** | moneyRatio | **2026-11-05 新增**：`derived: yesterdayPnl` = `(T-1 确认价 − T-2 确认价) × 份额`，已确认真实值、与实时通道无关；同为 104px、`QUOTE_TYPES`、`sortMetrics（金额 / 涨幅）`、客户端整组排序 |
| `_actions` | 操作 | actions | fixed right，88px（2026-11-02 由 140 收敛，常驻置顶 / 特别关注两个状态按钮） |

> 现有"最新价"的 `v-if realtimeEnabled` 双分支，统一收进 `money` renderer 内部，由 `realtimeField` 驱动；**模板不再出现双分支**。（`riseFall` renderer 曾承担同一职责，随 `change_pct` 列在 #2641 删除后一并移除——`RiseFallText` 组件本身仍被 `return_*` 等收益类列使用。）

### 实施偏差（MVP 阶段，已落地）

为降低与 #980 重构的冲突面、避免丢失既有交互，下列列**暂保留原模板**（未纳入 v-for），仅 7 个纯数据列（created_at / current_price / holding_quantity / position_market_value / added_return / holding_pnl / day_pnl）走 columnDefs 驱动；**2026-11-05 拆列后为 8 个**（新增 `yesterday_pnl`，`day_pnl` 由「当日盈亏」拆出「昨日盈亏」独立列；2026-11-06 `day_pnl` 升级回「当日盈亏」真实值优先口径）：

- `product`：含「添加/编辑标签」按钮（`openTagEditor`），逻辑较特殊，renderer 暂未承载该交互。
- `_marker`：置顶/关注图标列，纯展示 + 行 hover 样式，保留原模板。
- `_selection`：`v-if="batchMode"` 的多选列，el-table 内置 type，不入 renderer。
- `_actions`：含 `v-if="!batchMode"` 显示 `-`、`tooltip`、`status==='HOLDING'` 禁用删除，保留原模板更稳妥。

> 数据列的 `current_price` 实时覆盖双分支已成功内聚进 renderer（核心诉求达成）。
> 待 #980 合入、数据列驱动稳定后，再将 product/actions 切到 renderer，最终删除全部硬编码列。

## 4. 渲染分发（renderer 注册表）

新建 `frontend/src/views/asset/watchlist/columnRenderers.tsx`（或 `.vue` 渲染函数），按 `ColumnRenderer` 枚举集中实现各单元格渲染，签名统一为：

```ts
(row: WatchlistRow, def: ColumnDef, ctx: RenderCtx) => VNode
// ctx 内含：realtimeEnabled, getValuationItem, allTags, 各 open 回调等
```

模板改为：

```vue
<el-table-column
  v-for="def in visibleColumns"
  :key="def.key"
  :label="def.label"
  :width="def.width"
  :min-width="def.minWidth"
  :align="def.align"
  :fixed="def.fixed"
  :sortable="def.sortable"
  :sort-method="def.sortMethod"
>
  <template #default="{ row }">
    <component :is="resolveRenderer(def.renderer)" :row="row" :def="def" :ctx="renderCtx" />
  </template>
</el-table-column>
```

## 5. 与实时数据链路的衔接

- `renderCtx.getValuationItem(symbol)` 仍来自页面现有的 `useRealtimeQuotes` 实例（不新建）。
- renderer 内判断：`if (def.realtimeField && ctx.realtimeEnabled && ctx.getValuationItem(row.symbol))` → 用估值项字段，否则用 `row[def.key]` 静态值。逻辑内聚在 renderer，**不在模板散落**。
- 新增实时字段（如 #990 走势所需的历史点）一律经 `realtimeDataSources.ts` 扩展，renderer 只消费，符合 `realtime-data-sources.md` 约束。
- ⚠️ **两列盈亏不吃 `realtimeField`**：`day_pnl` / `yesterday_pnl` 由 `RenderCtx.derived(kind, row)` 派发到 `todayEstimateOf` / `yesterdayPnlOf`，判据是 `quote.source === "realtime"` 而非开关本身（见 §10）。

## 6. 为后续 issue 预留的扩展点

- **#993 表头自定义**：基于 `hideable` + 用户列顺序偏好（localStorage），`visibleColumns` 由 `columnDefs` 过滤/重排得到。
- **#992 拖拽排序**：拖拽只改 `visibleColumns` 顺序数组（持久化），不动 `columnDefs` 源定义。
- **#990 Sparkline**：新增 `renderer: "sparkline"`，realtimeField 扩展为含历史序列；renderer 内部决定走哪条数据源。

## 7. 实施步骤（MVP 分层）

1. ✅ 新建 `columnDefs.ts`（§3 清单）+ `columnRenderers`（§4 分发），**不删**原硬编码列。已提交。
2. ✅ 在 `index.vue` 内用 `v-for` 渲染 `dataColumns`（7 个纯数据列）覆盖原硬编码数据列；`product`/`_marker`/`_selection`/`_actions` 保留原模板（见 §3 实施偏差）。实时覆盖双分支已内聚进 renderer，`pnpm run typecheck` 零错误。已提交。
3. ⏳ 删除硬编码数据列，仅保留 `columnDefs` 驱动；并把 `product`/`actions` 也切到 renderer。**待 #980 重构合入、数据列驱动稳定后执行**（避免与 #980 改动区域冲突）。
4. ⏳ 补单元测试：列定义完整性（key 唯一、renderer 均注册）、排序方法正确。
5. ⏳ 之后 #990/#992/#993 各自在 columnDefs 上增量开发。

> 过渡期策略：步骤 2 与步骤 3 之间可停留，确保 #980 重构合入时不冲突（本设计为新增文件，#980 改的是其它区块）。

## 8. 验收标准

- 新增一个展示字段（如某实时指标）只需：在 `columnDefs.ts` 加一条 + 在 renderer 注册表加一个分支；**不修改 `index.vue` 模板主体**。
- 现有全部列行为（排序/实时覆盖/标签/操作/置顶图标）与重构前视觉与功能一致。
- `pnpm run typecheck` 零错误。

## 9. 品类视图列集（#1285，2026-09-10；2026-11-05 拆列后同步）

引入列「视图作用域」，解决「混合视图把所有品类列并集导致默认超宽」：

- `ColumnDef.scope`：
  - `"mixed"`：混合视图（未按品类筛选）也显示的**通用列**——`product` / `day_pnl`（当日盈亏）/ `yesterday_pnl`（昨日盈亏）/ `current_price` / `trend` / `holding_quantity` / `position_market_value` / `holding_pnl` / `_actions`（**顺序即默认展示顺序**，2026-10-30 重排：盈亏列前移到第二个数据列；2026-11-05 拆列后两列盈亏并排；口径见下方「列序重建与默认列序」；**#1421/#1422/#1425 修订**：原集只有 4 列、默认视图信息量过低；#1422 一度扩到 11 列 ≈1338px，#1425 收敛回 8 列；**#2640 起** `created_at` 降为默认隐藏、`day_pnl` 升为默认可见；**2026-10-26 起**预算一度放宽到 1132px，`trend` 恢复默认可见；**#2641** 删掉 96px 的 `change_pct` 列；**2026-11-05** 新增 104px 的 `yesterday_pnl` 且两列常驻，预算提到 **1088px**、接受表格内部横滚，见 §10 与下方「默认列预算」）；
  - `"category"`（默认）：**品类专属列**，仅当「类型筛选命中单一品类」时显示。
  - **通用列判定标准（#1421）**：该列对「**全部品类**」或「**全部可交易品类**（`TRADABLE_TYPES` 7 类）」都成立、不会恒为 `—` → 归 `"mixed"`；只有**真品类专属列**（可转债条款 / 指数估值 / 基金回撤 / 关联 / 投顾指标）留 `"category"`。
- `ColumnDef.appliesTo`：适用 `asset_type` 列表（缺省＝全部品类）。**它是品类视图的判据，与 `scope` 无关**：`scope` 只回答「混合视图要不要出现」。如持仓/市值/收益类列只对 `TRADABLE_TYPES`（不含 `index`/`manager`/`portfolio`）；`current_price` 与**两列盈亏**（`day_pnl` / `yesterday_pnl`）用 `QUOTE_TYPES`（含 `index`——指数无持仓、金额 `—`，但涨跌幅成立）。
- `ColumnDef.sortBy`：**排序代理字段**，用于前端派生列（在 `row` 上没有同名字段）把排序交给后端。⚠️ **吃实时价的列不用它**（见下条）：后端只有上一交易日收盘，代理到后端等于「按昨天的数排」。
- `ColumnDef.sortOrders`（2026-10-30）：表头点击的排序档位循环（EP `sort-orders`）。涨跌/金额类列写 `["descending","ascending",null]`，第一次点击即降序——默认的「升序优先」会先给用户看一遍亏得最多的。**复合列（带 `sortMetrics`）写两档** `["descending","ascending"]`：换方向一次到位，不夹「取消」（D75）。
- **排序走哪条路（`useWatchlistTable.onSortChange`，2026-10-30 整组化）**：

  | 列 | 走哪 | 为什么 |
  |---|---|---|
  | `day_pnl`（当日盈亏）/ `yesterday_pnl`（昨日盈亏）/ `current_price`（最新价） | **客户端整组排序**：`data.setClientSort(key, order, valueOf)` → 对**全量** `allItems` 排 → 本地分页 | 后端 `current_price` / `change_pct` 来自 `price_history` 最近一根收盘（job 每天 17:30 跑），盘中就是**上一交易日**的数。按它排 = 按昨天的涨幅排，与列里显示的今日实时值不是同一个数；两列盈亏都是前端派生，后端没有对应字段 |
  | 其余列 | `handleSortChange` → 后端 `sort_by/sort_order` | 这些值后端就有，跨页一致由后端保证 |

  ⚠️ **不再有「只排当前页」这一档**。#1333/#2641 时代的实时分支只排当前页，第 2 页重新从最大/最小开始，用户看到的就是「点了排序但顺序乱」（2026-10-30 用户实测）。整组排序的三条对齐规则（置顶前置 / 缺值垫底 / 稳定排序）见 `views/asset/watchlist/clientSort.ts` 文件头；名单唯一出口是 `clientSort.ts` 的 `CLIENT_SORT_KEYS = ["day_pnl", "yesterday_pnl", "current_price"]`。

- **复合列的两行数口径（2026-10-30 首版 → 同日二次优化，D73/D75；2026-11-05 拆列后共四个）**：自选表有**四个**复合列（金额 + 比例），两行数**各排各的**：
  | 列 | 主行（`amount`） | 副行（`ratio`） | 排序走法 |
  |---|---|---|---|
  | `day_pnl` 当日盈亏 | 当日盈亏（元，真实值优先、估值兜底） | 当日涨跌幅（%） | 客户端整组（吃实时价） |
  | `yesterday_pnl` 昨日盈亏 | 昨日盈亏（元） | 昨日涨跌幅（%） | 客户端整组（已确认价） |
  | `position_market_value` 持仓市值 | 持仓市值（元） | 占投资类总市值（%） | 后端字段（`position_market_value`；⚠️ 与金额**恒同序**，分母是全局常数） |
  | `holding_pnl` 持仓收益 | 持仓收益（元） | 持仓收益率（%） | 后端字段（`holding_pnl` / `holding_pnl_percent`） |

  - 口径的唯一入口是 `views/asset/watchlist/sortMetric.ts`（`SortMetric = "amount" \| "ratio"` + `pickSortMetric` + `normalizeSortMetric`）。**`DayPnlMetric` / `pickDayPnlMetric` 已删除**：保留别名会让「哪套语义才是真的」重新分叉；读盘旧值 `pct` 自动迁移为 `ratio`。
  - ⚠️ **两列盈亏虽共用 `SortMetric`，取值函数各自独立**：当日盈亏走 `todayEstimateOf`、昨日盈亏走 `yesterdayPnlOf`（`useWatchlistTable.ts`），绝不串数。
  - 列定义用 `ColumnDef.sortMetrics = { labels: { amount, ratio }, ratioSortBy? }` 声明；`ratioSortBy` 缺省 = 该列两种口径都走客户端整组排序（两列盈亏都没声明），给了 = 副行口径改走该后端字段。
  - 表头由 `components/CompositeSortHeader.vue` 渲染**常驻口径徽标**（`¥` = 金额 / `%` = 比例，单字符是因为**两列盈亏各只有 104px**），**点一下即切口径并按新口径重排**（不再有下拉层级）；口径按列 key 本地记忆（localforage `watchlist-sort-metrics`，不上云）。
  - 复合列的 `sortOrders` 只有两档 `["descending","ascending"]`：三档循环里「取消」夹在升降之间，切方向要多点一次且整表先跳回默认序。**代价是这几列不能点回默认序**（刻意取舍，见 decisions D75）。
  - #2641 曾把当日盈亏排序代理到 `change_pct`，等于「按金额排序」在实现上并不存在。判据：`__tests__/sortMetric.spec.ts`、`__tests__/sortDispatch.spec.ts`（口径 → 客户端取值 vs 后端字段；含「两列不串数」用例）、`__tests__/columnBudget.spec.ts`（四列都声明 `sortMetrics` 且 `sortOrders` 无 `null`）、`__tests__/clientSort.spec.ts`。
- `useWatchlistColumnVisibility(activeCategory)`：`activeCategory` = 类型筛选命中单一品类时为其 `asset_type`，否则 `null`（混合视图）。可见列 = 顺序 × 用户显隐偏好 × 视图作用域：
  - 用户显式开启（`shown`）→ **任何视图都显示**（覆盖视图作用域与默认隐藏）；
  - 默认隐藏且未开启 → 隐藏；
  - 其余按 `scope`/`appliesTo` 判定。
- `isHidden(key)` 语义 = 「**当前视图下是否可见**」，设置面板勾选框与表格所见一致（勾上即任何视图都显示）。
- 列宽表达（#1421）：非固定列一律用 `ColumnDef.minWidth`，`ColumnDef.width` 只给固定列（`product` / `_actions` / `_selection`）。原因：EP 只把「无数字 `width`」的列纳入容器余量分配（`flexColumns`），全列固定宽会让表格宽度恒等于 Σ 列宽、容器再宽也不铺满。
- **默认可见列总宽 ≤ 1088px（2026-11-05 起，owner 拍板）**：1040 是当年按最受约束的 1366×768 推出的「不横滚」值；2026-10-26 曾为留住走势列放宽到 1132 并接受表格内部横滚，#2641 删 `change_pct`（96px）+ 2026-11-02 操作列 140→88 后实测回到 984、上限复位 1040。**2026-11-05 owner 明确：「今日估算 / 昨日盈亏」两列都必须常驻，接受横向滚动**——新增 `yesterday_pnl` 104px 且不按「进一出一」减列，预算 984 → 1088、余量用满。要再加默认列仍须在 PR 里说明宽度来源并同步本口径与 `columnBudget.spec.ts` 的 `BUDGET`。横向滚动只发生在**表格内部**（`.el-table` 外框 = 容器宽，页面级横滚禁止），且 `product`（左冻结）与 `_actions`（右冻结）恒定不滚。见 `frontend/design.md`「冻结列与横向滚动规范」§4/§5。历史数字（1040 / 1132 / 984）只叙述沿革，**不再作为判据**。

#### 默认列预算（2026-11-05，拆列后实测）

按 `visibleColumns` 的真实判据（`hideable && !defaultHidden && scope==="mixed"`）逐列相加（`columnDefs.ts` 经 esbuild 打包后取 `width ?? minWidth` 求和，不是手算）：

| 列 | product | day_pnl 当日盈亏 | yesterday_pnl 昨日盈亏 | current_price | trend | holding_quantity | position_market_value | holding_pnl | _actions |
|---|---|---|---|---|---|---|---|---|---|
| px | 232 | 104 | 104 | 96 | 92 | 104 | 140 | 128 | 88 |

合计 **1088px**（上限 1088，**余量 0，已用满**）。相比拆列前的 984 只多了新增的「昨日盈亏」104px —— 其余列宽一律没动。三点必须写清楚，否则下一个人会把账算错：

1. **走势列默认可见是 owner 的明确要求**：`trend` 曾因 1040 预算退到 `scope:"category"`（#2650），导致自选页默认的「持仓」分组看不到走势列；2026-10-26 改回 `"mixed"` 并把预算放宽到 1132。#2641 删掉 `change_pct`（96px）后，`trend` 留在混合视图的同时总宽回到 1040 以内——当时不需要再放宽预算。2026-11-05 拆列后预算 1088，**代价就是表格内部横滚，owner 已确认接受**。
2. **#2640 的「进一出一」在本次不适用**：#2640 用 `created_at`（104）换 `day_pnl`（104）；2026-11-05 新增 `yesterday_pnl` 时**没有**再减一列——两列必须并排常驻，故预算 984 → 1088。
3. **不得再静默加宽**：再加默认列必须同步改 `columnBudget.spec.ts` 的 `BUDGET` 与本表；超限时该用例会打印逐列账目。余量已是 0，**没有免费额度**：操作列多一个常驻按钮就要多 28px（24 控件 + 4 gap）。

#### 列序重建与默认列序（2026-10-30；2026-11-05 增列）

- **默认列序** = `columnDefs.ts` 数组顺序（改序不影响宽度，预算口径不变）。口径：**越靠左＝今天越需要知道**——今日变动（当日盈亏 → 昨日盈亏）→ 价格 → 走势 → 持仓规模。据 owner 反馈「当日盈亏默认排得太后」而重排：盈亏列由倒数第二前移到第二个数据列；2026-11-05 拆列后 `yesterday_pnl` 紧跟 `day_pnl`。
- **用户拖拽顺序优先**于默认序；重建收敛在纯函数 `views/asset/watchlist/columnOrder.ts` 的 `rebuildColumnOrder(defs, order)`。
- ⚠️ **持久化的 `order` 只含「当时可见」的列**（写入侧 `useWatchlistStickyLayout.headerKeys()` 取的是过滤后的 `dataColumns`，通常 7~9 个 key），而可拖拽槽位约 50 个。**它不能当全量顺序用**：旧实现「按槽位 shift、队列空后保留原位」，于是同一列既占了别人的槽位、又留在自己的原生槽位 ⇒ **表头同一列出现两次**（2026-10-30 用户实测：走势 / 持有数量 / 持仓市值 / 添加后涨幅 / 持仓收益 各两遍，当日盈亏一前一后）。现口径是「先凑齐全量可拖拽列（排过的按 `order`，没排过的按默认序补到队尾）再填槽位」，老用户的坏缓存**无需「恢复默认」即自愈**。新增 `yesterday_pnl` 后老缓存里没有这个 key，走同一条自愈路径补进队尾。判据：`__tests__/columnOrder.spec.ts`（含旧算法的变异探针，以及「老缓存无 `yesterday_pnl` 也能自愈」用例）。
- **品类视图的列集由 `appliesTo` 决定，与 `scope` 无关**（`scope` 只决定「混合视图要不要出现」）：新增 `mixed` 列时必须检查它在**经理 / 投顾组合**等无行情、无持仓语义的品类视图里是否也需要 `appliesTo` 收窄（#1425：最新价 → `QUOTE_TYPES`；#2641：当日盈亏 → `QUOTE_TYPES`；2026-11-05：新增的「昨日盈亏」同样用 `QUOTE_TYPES`）。

## 10. 两列盈亏口径（2026-11-05：#2640「当日盈亏」一分为二）

### 10.1 为什么要拆

#2640 新增的「当日盈亏」列，静态口径算的是 `(row.current_price − row.prev_close) × 份额`。后端 `compute_latest_quote` 取的是最近两根**已确认**价：

| 价点 | 含义 | 前端字段 |
|---|---|---|
| T | 今日盘中实时价 / 估值净值 `gsz` | `quote.currentPrice`（仅 `source === "realtime"`） |
| T-1 | 最近一根已确认收盘价 / 确认净值（#824 规则：T 日不回填） | `row.current_price`（后端 `close`）；实时链路的 `quote.prevClose` / `dwjz` / `parts[4]` |
| T-2 | 上一根已确认价 | `row.prev_close`（后端 `prev_close`） |

未开实时估值时，那列算的是 **T-1 相对 T-2，即昨天已确认的真实盈亏**，却被命名为「当日盈亏」；用户盘中真正想看的是**今天的估算值**。实时估值开关默认关闭、收盘/休市 `status=closed` 不刷新，所以多数时候页面上挂着的是昨天的数。#2641 又删掉了「今日涨跌幅」列（`change_pct` / `realtimeField: "changePct"`，理由是「和当日盈亏百分比是同一个数」），把估算涨跌幅这个展示语义一起删没了。

### 10.2 现行口径（唯一出口 `views/asset/watchlist/dayPnl.ts`）

> **2026-11-06 升级**：「今日估算」列改名为「**当日盈亏**」，口径由「一律估算」升级为「**真实值优先、估值兜底**」——有今天的真实值就用真实值，没有才用盘中估值填充，且只有估值态挂「估」徽章。

| 列 | 计算 | 数据源 | 视觉 |
|---|---|---|---|
| **当日盈亏** `day_pnl` | `(T 价 − T-1 已确认价) × 份额`；比例同基准 | T 价取**真实值优先**：股票盘后=收盘价、基金净值公布后=官方净值（`NAV`/`dwjz`，`confirmed` 态）；未确认时用盘中估值价（股票实时价 / 基金 `GSZ`）。基准恒为 `row.current_price`（T-1），**绝不**取 `quote.prevClose` | **仅估值态**带「估」徽章 + `ESTIMATE_DISCLAIMER` tooltip（已确认真实值 / 无值不挂）；无实时行情时显示 `—`，**绝不**回落到昨日数字 |
| **昨日盈亏** `yesterday_pnl` | `(T-1 确认价 − T-2 确认价) × 份额` | 纯静态，`row.current_price` / `row.prev_close`，与实时通道无关 | 已确认真实值，无徽章 |

- **确认态判定（单一出口 `utils/quoteStatus.ts` 的 `isConfirmedQuote`）**：
  - 基金：净值日期（`jzrq` / `PDATE`）== 今天 ⇒ 官方净值已公布 ⇒ `confirmed`；
  - 场内：行情日期 == 今天 **且** 行情时刻 ≥ 15:00（腾讯时间戳 `parts[30]`）⇒ 当日收盘价已定 ⇒ `confirmed`；
  - 其余一律 `estimated`（含静态回退价，它根本不进本判定）。
  - ⚠️ 判据落在**数据源自带**的日期/时刻，不靠本地时钟——早上打开页面行情源可能还挂着昨天的收盘价，按当前钟点判会把它误当今天的确认值。
- **命名**：两列 label 分别是「当日盈亏」「昨日盈亏」，语义清晰、不重叠；汇总条 `WatchlistSummaryBar.vue` 的 props 仍叫 `todayEstimate` / `yesterdayPnl`（技术 kind 保留以兼容用户已持久化的排序 / 口径偏好）。
- **2026-12-21 两处盘后取数修复（#1864）**：
  ① `FundValuationLast` 批量接口在净值公布后会把 `GSZ` / `GSZZL` 清成 null（只剩 `NAV` + `NAVCHGRT`），
  旧解析器只认 `GSZ` ⇒ 盘后所有基金被判「没取到」⇒ 进 50 只上限的降级通道 → 大面积无行情。
  现改为 `GSZ` 缺失时回落 `officialPrice`（`NAV`）、涨跌幅回落 `NAVCHGRT`；
  ② `fetchClosingSnapshot` 旧实现在 `getHoldings()` 为空时提前 return，但**先把当天标记写掉了**
  （页面 setup 时列表还没回来）⇒ 当天再也不会重试。现标记落在「真的取到数」之后，
  且 `manualRefresh()` 在休市分支也补一次快照机会（列表到位后由 watch 触发）。
- **盘中动态**：自选页首访默认开启实时估值（`useRealtimeQuotes(getHoldings, getStaticPrice, { defaultEnabled: true })`，仅 localStorage 无记录时生效；用户显式关过仍尊重），「当日盈亏」随轮询刷新；**盘后**经 opt-in 的「收盘快照」取一次已确认价（股票收盘价 / 基金官方净值）注入列内展示真实值，`status` 保持 `closed`、不轮询。
- ⚠️ **`prevClose` 同名不同日**：实时链路的 `quote.prevClose` 是 T-1（昨收 / 昨净值）；后端 `row.prev_close` 是 T-2。**禁止互换**，且「当日盈亏」基准一律用 `row.current_price`（T-1），不用 `quote.prevClose`（基金 `NAV`/`dwjz` 在净值公布后已是 T 日值，当基准会算成 0）。旧 `valuationEngine.ts` 在实时源缺 `prevClose` 时会用注入的 `staticPriceProvider.prevClose` 补位（自选页给的是 `item.prev_close`），等于「今天减前天」多算一天——该兜底已删除，`getStaticPrice` 也不再返回 `prevClose`；缺基准一律留 null，由 `dayPnl.ts` 兜底 `row.current_price`（T-1）。
- **同源**：表格列与顶部汇总条都走 `dayPnl.ts`（`resolveTodayEstimate` / `resolveYesterdayPnl`），汇总比例按 Σ 基准市值加权、缺数行同时从分子分母剔除；汇总确认态 `status` 规则：混入任一估值行即挂「估」，全为已确认真实值才隐藏徽章。
- **排序**：两列都在 `CLIENT_SORT_KEYS` 里，`day_pnl` key 保留以兼容用户已持久化的排序 / 口径偏好，`yesterday_pnl` 是新增 key；取值函数各自独立，判据见 `__tests__/sortDispatch.spec.ts` 的「两列不串数」用例。

### 10.3 判据

`__tests__/dayPnl.spec.ts`（双口径、T/T-1/T-2、实时缺基准不碰 `row.prev_close`、命名不撞车）、`__tests__/columnBudget.spec.ts`（`BUDGET = 1088`、两列常驻且相邻、derived 不同）、`__tests__/columnOrder.spec.ts`（默认列序 + 老缓存自愈）、`__tests__/sortDispatch.spec.ts`（两列独立整组排序）、`__tests__/columnGroups.spec.ts`（新列已登记 `COLUMN_GROUP_MAP`）。
