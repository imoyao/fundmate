---
title: 自选页「品类视图统一表」设计（watchlist-category-views）
---

# 自选页「品类视图统一表」设计（watchlist-category-views）

> 状态：设计定稿 + Phase 1 / Phase 2a / Phase 2b 实现（#4022 / #4024）+ #4035 个股估值落库。
> 关联：`watchlist-column-defs.md`（列定义地基）、#995（columnDefs 数据驱动）、#1285（品类差异化列集）。
> 性质：设计依据 + 事实标准（列模板与口径为唯一真相源，改列前先读本文件）。

## 1. 谁的什么问题

自选页已支持「按品类筛选」（类型筛选命中单一 `asset_type` 即进入品类视图），但**品类视图此前只做了「列集裁剪」**：靠 `ColumnDef.appliesTo` 决定哪些列出现，**没有按品类重排默认列序、也没有为每个品类定义「默认可见的统一表」**。后果：

- 混合视图的通用列（当日盈亏 / 最新价 / 持仓等）与零散品类列混在一起，**为了顾全所有类型**而显得杂乱；
- 单个品类真正关心的指标缺失或默认隐藏：
  - **基金经理**：只有「所属公司」，缺综合评分（总分）、从业年限、任职年化、在管规模、最佳回报、权威代表作；
  - **基金**：缺基金经理关联、区间/年化收益、规模、基金公司、基金类型、风格/仓位；
  - **可转债**：缺转债价格、转股价值、双低、剩余规模、正股，下修三列常驻把表撑宽；
  - **投顾组合**：已有 20+ 品类列**全部 `defaultHidden`**，筛选后反而看不到核心指标；
- 用户明确要求：**筛选到单一品类后，表格按该品类重绘成一张「统一表」**，并预留卡槽供后续补数据。

## 2. 设计原则

1. **混合视图口径不变**：`scope: "mixed"` 的默认列集与 `BUDGET = 1088px` 不动（`__tests__/columnBudget.spec.ts`）。
2. **品类视图由「模板」驱动**：每个 `asset_type` 一份 `CATEGORY_VIEW_TEMPLATES`，声明**默认可见列 + 列序 + 预留卡槽**。
3. **用户偏好优先**：`hidden` > `shown` > 用户拖拽 `order` > 品类模板 > 列定义默认值。老缓存无需「恢复默认」。
4. **诚实降级**：本地库缺数据的指标显 `—`（不用 0 兜底、不编造）；缺失字段仍可作为「预留卡槽」登记。
5. **不新增上游抓取**：Phase 1 只读本地库（`managers` / `manager_score` / `funds` / `fund_managers` / `manager_tenures` / `daily_worth` / `convertible_bond_terms`），不触发 MCP / 外部请求。
6. **页内批量补算**：新增展示字段全部走「展示专用」链路（分页后只补当前页），不破坏排序与分页性能。

## 3. 视图判定与优先级

### 3.1 当前品类

沿用现行判据（`index.vue`）：

```ts
const activeCategory = computed<string | null>(() =>
  toolbar.selectedAssetTypes.value.length === 1
    ? toolbar.selectedAssetTypes.value[0]
    : null
);
```

- `activeCategory == null` → **混合视图**（未筛选或命中多品类）；
- `activeCategory != null` → **品类视图**（命中单一品类）。

### 3.2 默认可见性判定（改后）

```
固定/不可隐藏列（product / _actions） → 恒显示
用户显式 hidden                     → 隐藏
用户显式 shown                      → 显示（覆盖任何视图与 defaultHidden）
defaultHidden 且不在当前品类模板     → 隐藏
混合视图：scope === "mixed"
品类视图：appliesTo 含当前品类 且 key ∈ 当前品类模板.columns
```

说明：

- **模板覆盖 `defaultHidden`**：投顾组合的 `return_1y` 等列在混合视图仍默认隐藏（`defaultHidden: true`），但在 `portfolio` 品类模板中默认可见。
- **非模板列仍可手动开启**：不在模板中的品类列（如可转债的下修三列、基金的近 1 月）在品类视图默认隐藏，用户在「列设置」勾选后写入 `shown`，任何视图都显示（`toggleColumn` 语义不变）。
- **`toggleColumn` 的 `shown` 判定**改为「无显式 `shown` 时在本视图是否默认可见」，避免把模板已默认可见的列误记入 `shown`。

### 3.3 列序判定（改后）

- 用户 `order` 为空（从未拖拽）：品类视图按**模板列序**排列可拖拽列，非拖拽列（`product` / `_actions`）保持锚点；
- 用户 `order` 非空：用户排过的 key 在前，其余按**模板列序**补齐（`rebuildColumnOrder` 的「部分顺序不当全量用」不变量不变）。

实现上新增纯函数 `applyCategoryTemplateOrder(defs, category)`：只在可拖拽槽位内重排，模板列按 `columns` 顺序在前，其余列保持定义原序。再交给 `rebuildColumnOrder(defs, customOrder)`。

## 4. 品类模板（Phase 1）

> 列宽为 `minWidth`（固定列除外），品类视图允许**表格内部**横向滚动，但默认列集尽量克制。

### 4.1 基金经理 `manager`

| 列 key | 表头 | 宽度 | 数据来源 / 口径 |
|---|---|---|---|
| `product` | 代码/名称 | 232 | 经理姓名 |
| `manager_score` | 综合评分 | 96 | `manager_score(provider='htbr').payload_json.dimensions[key='overall']` 的 `percent`；title 带 `排名 rank/peer_count · 截至 as_of` |
| `manager_tenure` | 从业年限 | 112 | `managers.appointment_date` → `build_tenure_display`（复用既有 `manager_tenure_display`） |
| `manager_annualized` | 任职年化 | 96 | `manager_score(provider='ttfund').payload_json.performance.annualized_return`（百分数） |
| `manager_max_drawdown_3y` | 近3年回撤 | 96 | 同一 `ttfund.payload_json.risk_metrics.max_drawdown.year_3.value`（正数幅度%，与经理详情页一致，Phase 2a） |
| `manager_sharpe_3y` | 近3年夏普 | 92 | `risk_metrics.sharpe.year_3.value`（Phase 2a） |
| `manager_scale` | 在管规模 | 96 | `managers.sum_scale`（亿元） |
| `manager_best_return` | 最佳回报 | 96 | `managers.best_return` → `build_return_display`（复用既有 `manager_best_return_display`） |
| `manager_representative` | 代表作 | 180 | `build_manager_representative(db, mgr_id)`（在任满 1 年 + 权益优先 + 任期年化，权威口径）；title 带任期年化与任期天数 |
| `manager_company` | 所属公司 | 160 | `managers.company_id → fund_companies.name`（既有 `manager_company`） |

- 另增 `manager_fund_count`（在管基金数，`ttfund.profile.current_fund_count`）、`manager_volatility_3y`（近3年波动率，`risk_metrics.volatility.year_3.value`，Phase 2a）与 `manager_style_labels`（代表作投资风格标签，Phase 2b；#2044 纯函数 `judge_style` 三维度 concentration/industry/size，表格紧凑 Badge 最多 2 个、title 挂全部维度 basis），**默认不在模板内**（列设置可选，`defaultHidden: true`；本地自选经理 6/14 ≈43% 产出 ≥1 标签）。
- 旧 `manager_representative_funds`（`is_classic` 优先的多只列表）保留给旧消费方，**不再作为「代表作」主口径**。

### 4.2 基金 `fund`

| 列 key | 表头 | 宽度 | 数据来源 / 口径 |
|---|---|---|---|
| `product` | 代码/名称 | 232 | 基金名称 |
| `fund_manager` | 基金经理 | 150 | `fund_managers` + `managers`（在任优先；显示姓名，title 给全部经理） |
| `fund_return_1y` | 近1年 | 88 | `daily_worth`（累计净值优先，缺则单位净值）区间收益 |
| `fund_return_3y` | 近3年 | 88 | 同上，窗口 1095 天 |
| `fund_annualized_3y` | 近3年年化 | 104 | 同窗口首末点年化 `(末/首)^(365/天数)-1`，覆盖不足 365 天不出值 |
| `fund_max_drawdown` | 最大回撤 | 96 | 既有 `fund_max_drawdown`（近 3 年） |
| `fund_scale` | 规模 | 92 | `funds.scale`（亿元） |
| `fund_type` | 基金类型 | 104 | 既有 `fund_type`（`funds → fund_types`） |
| `fund_company` | 基金公司 | 140 | `funds.company_id → fund_companies.name` |

- 列设置可选（**不在模板内**）：`fund_return_1m`（近1月）、`fund_return_ytd`（今年以来）、`fund_equity_position`（股票仓位）、`fund_dominant_style`（风格）、`fund_morningstar_rating`（晨星评级，本地库当前覆盖 0，先暴露字段）、`fund_sharpe_peer_percentile`（夏普同类分位 0–100 越大越好，Phase 2a；依赖 `fund_risk_metrics` 当前口径快照与同类 ≥5 样本，覆盖不足显 `—`）、`fund_manager_tenure_return`（现任经理任期年化，Phase 2b；两点净值口径，共管取最早任期起点，覆盖不足 365 天为 `None`，`defaultHidden: true`；本地自选 109/247 ≥365 天 ≈44.1% 可出值）。

### 4.3 可转债 `bond`

| 列 key | 表头 | 宽度 | 数据来源 / 口径 |
|---|---|---|---|
| `product` | 代码/名称 | 232 | 转债名称 |
| `bond_price` | 转债价格 | 92 | `convertible_bond_terms.price` |
| `bond_double_low` | 双低 | 88 | `price + premium_rate`（`premium_rate` 为百分数，如 52.54 = 52.54%；即集思录「价格 + 溢价率×100」口径），任一缺失不出值 |
| `bond_premium_rate` | 转股溢价率 | 104 | 既有 |
| `bond_convert_value` | 转股价值 | 96 | `convertible_bond_terms.convert_value` |
| `bond_redeem` | 强赎状态 | 148 | 既有 |
| `bond_ytm` | 到期收益 | 96 | 既有 |
| `bond_rating` | 评级 | 84 | 既有 |
| `bond_remain_size` | 剩余规模 | 96 | `convertible_bond_terms.remain_size`（亿元） |
| `bond_stock_name` | 正股 | 104 | `convertible_bond_terms.stock_name` |

- 列设置可选（**不在模板内**，默认隐藏）：`bond_remain_years`、`bond_stock_pb`、下修三列（`bond_adjust_count` / `bond_last_adjust_date` / `bond_adjust_floor_price`）。

### 4.4 投顾组合 `portfolio`

模板（复用既有列，取消「新列默认隐藏」在品类视图的束缚）：
`product` / `return_1m` / `return_1y` / `return_ytd` / `max_drawdown` / `excess_return` / `advisor_holding_count` / `advisor_concentration` / `advisor_allocation_label` / `advisor_product_type`。

### 4.5 指数 `index`

模板：`product` / `current_price` / `day_pnl` / `yesterday_pnl` / `index_pe` / `index_dividend_yield` / `links`。

### 4.6 可交易品类（`stock` / `etf` / `crypto` / `reverse_repo` / `money_fund`）

基础模板：`product` / `day_pnl` / `yesterday_pnl` / `current_price` / `trend` / `holding_quantity` / `position_market_value` / `holding_pnl`；
`stock` / `etf` 额外加 `main_inflow`（主力净流入）。其余（`sector` / `added_return` / `holding_cost_price` / `stock_pe` / `stock_pb` 等）保持列设置可选（默认隐藏）。

`stock` 专属估值列（#4035，默认隐藏可选、归属「个股」分组）：`stock_pe`（PE(TTM) 当前值 + 近 5 年分位）、`stock_pb`（PB(LF) 当前值 + 近 5 年分位），单元格主显当前值、副显分位，title 挂口径 / 交易日 / 窗口；数据来自每日落库表 `stock_valuations`（Wind 股票域），缺失显 `—`。

### 4.7 预留卡槽（只登记、不渲染、不占宽度）

`CATEGORY_VIEW_TEMPLATES[cat].reserved` 登记「计划补的数据 + 来源」，**不进入 `watchlistColumnDefs`**，因此不影响列宽预算与列设置分组守卫：

#4035 落地后，**全部预留卡槽已清空**（`CATEGORY_VIEW_TEMPLATES` 各品类均无 `reserved`）。

已处理的卡槽：
- `manager_risk_metrics` → 拆成 `manager_max_drawdown_3y` / `manager_sharpe_3y` 进经理默认模板，`manager_volatility_3y` 为列设置可选（复用已预取的 ttfund 行，0 额外查询；本地自选覆盖 12/14）。
- `fund_peer_rank` → 落地为默认隐藏可选列 `fund_sharpe_peer_percentile`（复用 `peer_percentiles_for` 的同类夏普分位；本地当前口径 `acc_nav` 快照仅覆盖自选 103/380，后续靠 `fund_risk_metrics` 回填提升）。
- `manager_style` → 落地为默认隐藏可选列 `manager_style_labels`（复用 #2044 纯函数 `judge_style` 与 `manager_holdings._build_style_labels` 同口径，页级三张源表各一次 IN 查询 + 纯内存聚合；本地自选经理 6/14 ≈43% 产出 ≥1 标签，紧凑 Badge 最多 2 个）。`manager.reserved` 已清空。
- `fund_manager_tenure_return` → 落地为默认隐藏可选列（改用 `manager_representative._annualized` 两点净值口径，页级单条 CTE + 相关子查询做净值点查并年化，累计净值优先、缺失回退单位净值；共管取最早任期起点，覆盖不足 365 天为 `None`；本地自选 109/247 ≥365 天 ≈44.1% 可出值）。`fund.reserved` 已清空。
- `bond_put_price` → **移除不落地**：`convertible_bond_terms.put_convert_price` 全表 0 非空（代码注释明写「有列无写入源」），展示只会整列 `—`。
- `stock_valuation` → 拆分落地为默认隐藏可选列 `stock_pe` / `stock_pb`（各带近 5 年分位，#4035）：新建 market 域表 `stock_valuations`（唯一键 `(wind_code, trade_date)` 覆盖式 upsert）+ 每日 job `StockValuationSyncJob`（`target_kind='stock'`、`requires_targets=True`，目标池 = active 持仓 ∪ 自选 A 股，复用 #2944 `adapters/wind_stock_valuation` 真机验证数据源）；页级 `_prefetch_stock_fields` 读最新交易日一行，`stock.reserved` 已清空。与 #2944 只读端点边界：端点按需取 + 缓存 + 不落库（详情页实时问 Wind），本表每日落快照供列表页批量读，口径同源。

## 5. 后端字段与实现

### 5.1 新增展示字段（`WatchlistItemOut`）

- 经理：`manager_score_percent` / `manager_score_rank` / `manager_score_peer_count` / `manager_score_as_of` / `manager_annualized_return` / `manager_scale` / `manager_fund_count` / `manager_representative`（结构化 dict：`fund_code` / `fund_name` / `fund_type` / `start_date` / `tenure_days` / `annualized_return` / `is_co_managed` / `is_classic` / `basis`）。
- 基金：`fund_managers`（`[{code, name, is_current}]`）、`fund_return_1m` / `fund_return_1y` / `fund_return_3y` / `fund_return_ytd` / `fund_annualized_3y`、`fund_scale`、`fund_company`、`fund_morningstar_rating`、`fund_dominant_style`、`fund_equity_position`。
- 可转债：`bond_price`、`bond_convert_value`、`bond_remain_size`、`bond_stock_name`、`bond_double_low`（后两者部分字段原已在 schema，此处补齐下发）。
- Phase 2a 新增：经理 `manager_max_drawdown_3y` / `manager_sharpe_3y` / `manager_volatility_3y`；基金 `fund_sharpe_peer_percentile`。
- Phase 2b 新增：经理 `manager_style_labels`（`[{dim, key, label, basis}]`，仅 manager 有值，列设置默认隐藏可选）；基金 `fund_manager_tenure_return`（`float | None`，现任经理任期年化，列设置默认隐藏可选）。
- #4035 新增（个股，仅 `asset_type=stock` 命中 `stock_valuations` 时有值，列设置默认隐藏可选）：`stock_pe` / `stock_pb`（PE(TTM) / PB(LF) 当前值）、`stock_pe_percentile` / `stock_pb_percentile`（近 5 年历史分位 0–100，越大越贵）、`stock_valuation_date`（交易日 YYYY-MM-DD）。亏损股负 PE 由适配器丢弃为 `None`（前端显 `—`，不写 0）。

**均不在 `USER_SORTABLE_FIELDS` 白名单内**，属展示专用字段，不参与后端排序（排序仍可走既有列）。

### 5.2 取数实现（页内批量）

- 新增模块 `backend/app/services/watchlist_display/category_fields.py`：
  - `prefetch_category_fields(db, symbols)`：按页 symbol 一次 IN 查齐
    - 经理：`ManagerScore`（`mgr_code in (...)`，provider=htbr/ttfund）+ `build_manager_representative`；
    - 基金：`fund_managers → managers` + `manager_tenures(current)`、`funds`（scale / style / equity_position / rating / company）、`fund_companies`；
  - `apply_category_fields_cached(out, symbol, asset_type, ctx)` / `apply_category_fields_uncached(out, symbol, asset_type, db)`：按 `asset_type` 写入字段（批量版 / 逐行回退版）；
  - `compute_fund_return_fields(nav_rows)`：纯函数，输入 3 年净值行，输出区间/年化收益。
- `BatchContext._prefetch_display_fields()` 追加一次 `prefetch_category_fields` 预取；
- 基金收益复用 `_prefetch_fund_drawdowns` 已加载的 3 年 `daily_worth` 行（不再查第二遍），把结果存进 `ctx._fund_returns`，经 `ctx.get_fund_return(symbol)` 取用；
- `fields.apply_deferred_display_fields()` 两条路径均追加 `apply_category_fields_cached` / `apply_category_fields_uncached`；
- 可转债新字段（price / convert_value / remain_size / stock_name / double_low）在既有 `_apply_bond_fields*` 中随条款快照一起写入。
- Phase 2b 页级预取：`_prefetch_manager_style_labels` 对代表作基金码一次 IN 查齐 `fund_holdings` / `fund_industry_allocs(scheme=csrc)` / `index_constituents` 三张源表并纯内存聚合后调用 `judge_style`；`_prefetch_fund_tenure_returns` 取现任经理最早任期起点后以单条 CTE + 相关子查询做两点净值点查并年化。高分支逻辑已拆为低 CC helper，满足 `guard_service_size.py`（新增文件 `max_cc ≤ 20`）。
- #4035 页级预取：`_prefetch_stock_fields` 对页内 symbol 转 Wind 代码后一次 IN 查 `stock_valuations` 并按 `trade_date` 倒序取每只最新交易日一行，写入 `stock_pe` / `stock_pb` / `stock_pe_percentile` / `stock_pb_percentile` / `stock_valuation_date`（批量与逐行回退口径一致）。新表 `stock_valuations` 归 market 域，注册于 `db_factory.DOMAIN_TABLES`；新 job `StockValuationSyncJob` 注册于 `orchestrator` 并加入 `daily_scheduler._JOB_TEMPLATES`（`SCHEDULER_STOCK_VALUATION_ENABLED` / `_CRON`，默认 `20 18 * * *`，登记在 `backend/.env.example`）。

### 5.3 性能与口径

- 所有新增字段只对**当前页**（≤ per_page）补算；基金净值查询复用既有 3 年窗口查询；
- `build_manager_representative` 对页内经理逐个现算（13 位自选经理实测合计 ~0.36s），页面经理数 ≤ 20，可接受；
- 业务日统一 `today_shanghai()`；
- 数据缺失一律 `None` → 前端 `—`。

## 6. 前端实现

- 新增 `frontend/src/views/asset/watchlist/categoryViews.ts`：
  - `CATEGORY_VIEW_TEMPLATES`（列模板 + `reserved` 卡槽）；
  - `isInCategoryTemplate(category, key)`；
  - `applyCategoryTemplateOrder(defs, category)`（纯函数，保序不丢列、非拖拽列锚点不动）。
- `useWatchlistColumnVisibility.ts`：
  - `orderedColumns` = `rebuildColumnOrder(applyCategoryTemplateOrder(defs, activeCat), customOrder)`；
  - `isVisibleInView` 接入模板；
  - `visibleColumns` 中 `defaultHidden` 让位于模板；
  - `toggleColumn` 的 `shown` 判定改用「本视图默认是否可见」。
- `columnDefs.ts`：新增经理 / 基金 / 可转债列定义，补齐 `COLUMN_GROUP_MAP` 分组（否则 `columnGroups.spec.ts` 红）。
- `columnRenderers.tsx`：新增 `manager` / `fund` / `stock` 三个 renderer，扩展 `bond` renderer；空值统一 `—`。`stock` renderer 主显 PE/PB 当前值、副显近 5 年分位，title 挂口径 / 交易日 / 窗口。
- `types.d.ts`：补全 `WatchlistItem` 新字段类型（含此前漏登记的 `manager_tenure_display` / `manager_best_return_display` / `manager_representative_funds`）。

## 7. 守卫与测试

- 前端：
  - `__tests__/categoryViews.spec.ts`：模板列 key 必须存在、适用于当前品类、可隐藏；模板不引用 `scope:"mixed"` 但 `appliesTo` 不含该品类的列；`applyCategoryTemplateOrder` 不丢列 / 不重复 / 非拖拽列锚点不动；预留卡槽不进入 `watchlistColumnDefs`；Phase 2a/2b 可选列 `defaultHidden: true`、`hideable: true`、`draggable: true` 且不进默认模板。
  - `columnGroups.spec.ts`：新增列必须进 `COLUMN_GROUP_MAP`。
  - `columnBudget.spec.ts`：混合视图预算不受影响。
- 后端：
  - `backend/tests/services/test_watchlist_category_fields.py`：覆盖经理评分 / 代表作 / 基金收益 / 基金经理关联 / 可转债双低与缺失降级；Phase 2b 覆盖风格标签与任期年化有值/缺失两条路径；#4035 覆盖个股估值有值/缺失、批量 ctx 与逐行回退一致性。
  - `backend/tests/services/sync/test_stock_valuation_job.py`（#4035）：目标池过滤（只留 A 股股票，剔除 ETF/可转债）、覆盖式 upsert 幂等、新交易日追加、None 不抹旧值、数据源不可用/上游异常诚实记 FAILED、空池合法 SUCCESS。
  - 真机端到端验证：隔离临时 SQLite + 真实 Wind 数据源跑 `StockValuationSyncJob` → `stock_valuations` 落库 → `_prefetch_stock_fields` 读回一致。
  - `scripts/guard_watchlist_active_scope.py`：新模块登记进 `NO_FETCH_MODULES`。
  - `scripts/guard_service_size.py`：新模块落在 `NEW_FILE_LIMITS`（≤800 行 / 单函数 ≤120 行 / cc ≤20）。

## 8. 分期

- **Phase 1（已合入 #4023）**：品类模板 + 经理 / 基金 / 可转债 / 投顾 / 指数 / 可交易品类默认列重排；新增后端展示字段与批量补算；预留卡槽登记。
- **Phase 2a（#4024 拍板，已合入 #4029）**：经理近3年回撤/夏普进默认模板（波动率列设置可选）；同类夏普分位作为默认隐藏可选列接入；剔除死数据卡槽 `bond_put_price`。
- **Phase 2b（#4024 拍板，已合入 #4032）**：经理投资风格 `manager_style_labels`（#2044 纯函数判据，紧凑 Badge 最多 2 个）与基金现任经理任期年化 `fund_manager_tenure_return`（两点净值口径）均落地为默认隐藏可选列；`manager.reserved` / `fund.reserved` 清空。
- **Phase 2c（#4035）**：个股估值 `stock_valuation` 拆分落地为默认隐藏可选列 `stock_pe` / `stock_pb`（各带近 5 年分位）；新建 `stock_valuations` 表 + 每日 job（目标池 active 持仓 ∪ 自选 A 股，Wind 股票域）；`stock.reserved` 清空，全部预留卡槽清零。
- **Phase 2 剩余（后续）**：基金风险快照回填以提升同类分位与经理风格标签覆盖；按需开放排序与筛选。
- **不做（边界）**：不改混合视图列集与 1088 预算；不新增外部抓取；不改变用户 `hidden/shown/order` 的持久化格式；不为品类视图新增独立持久化键。
