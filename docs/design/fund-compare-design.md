---
title: 基金 / 指数 / 基金经理对比功能设计（统一对比框架）
---

# 产品对比功能设计（基金 · 指数 · 基金经理）

> 源 issue：CNB `#1969`（@imoyao 2026-12-24 提，要求「先出方案 + 读代码看我们有哪些数据」）。
> 状态：**方案 v1（待 owner 拍板）**，本 PR 只交付设计文档 + 高保真原型，不改运行时代码。
> 配套原型：`docs/design/fund-compare-prototype.html`（单文件，可直接浏览器打开）。

## 0. 一句话结论

**一套框架、三个品类、一个「对比篮子」**：所有品类共用「加入对比 → 底部对比栏 → `/compare/:assetType`」这条动线，
对比页骨架固定为 **标的槽位 → 口径条 → 归一化走势 → 指标对比表（若干块）**；品类差别只体现在**维度块不同**
（基金：业绩/风险/持仓/费率；指数：收益/估值/成分；经理：代表作/分年度/风格/重仓重叠）。
所有数值 **只呈现事实、按指标方向标「优 / 接近」，不给总分、不给「谁更好」的结论**（沿用 D112 合规边界）。

## 1. 现状盘点（代码实证，不猜）

| 能力 | 位置 | 现状 |
|---|---|---|
| 基金 1:1 对比 | `backend/app/services/fund_compare.py` + `domains/funds/fund_compare_views.py` | `GET /api/funds/compare/?fund_code_a=&fund_code_b=`，**只吃 2 只**；字段：快照风险指标 14 项 + 同类分位 + XIRR；带 `same_type`/`comparison_basis`/`metric_directions`/`caveats` |
| 对比抽屉 | `frontend/src/views/asset/portfolio/FundCompareDrawer.vue`（+ `useFundCompareDuel.ts`、`holdingOverlapModel.ts`） | 只在「持仓重叠度分析」里出现（`duplicate` / `watch` 两档），对决条 + 胜出项数；**不是独立页面** |
| 经理横向对比 | `backend/app/services/manager/manager_compare.py` + `domains/products/manager_compare_views.py` | `GET /api/products/manager-compare/?mgr_codes=`，**2–4 位**；代表作 / 风格 DNA / 风格漂移 / 风险快照 / 重仓重叠；前端 `views/product/components/managerCompare/*`，**挂在经理详情页里的一个区块** |
| 指数对比 | — | **没有**。指数只有单标的端点：`/api/products/index-profile/`、`/index-returns/`、`/index-weights/`、`/index-etf-compare/`、`/index-signals/` |
| 加入对比 / 对比栏 | — | **完全没有**（全仓 grep `加入对比|对比栏|compareList|comparePool` 0 命中）。唯一的多选入口是经理对比区块的 `ManagerComparePicker`（自己拉 `useAssetSearch`，状态仅活在区块内） |
| 全局资产搜索 | `GET /api/search/assets/`（`useAssetSearch`） | 六类源扇出（含 manager / index / fund），可作为「对比页加标的」的搜索后端，**不用新建搜索** |

**结论**：能力**散落在三个互不相通的入口**（抽屉 / 经理区块 / 无），没有「对比篮子」这个产品概念，
也没有同类品类的多标的对比接口 —— 这正是「页面太烂、接口太烂」的根因：缺的不是表格样式，是**一条统一的动线**。

## 2. 动线：对比篮子（加入对比 → 对比栏 → 对比页）

```
产品详情页 / 自选行 / 搜索结果 / 经理对比区块 / 重叠度抽屉
        │  点「对比」（toggle，不是收藏）
        ▼
   对比篮子（按品类分桶，每桶 ≤5）
        │  底部对比栏常驻（≥1 个才出现）
        ▼
  /compare/:assetType?symbols=a,b,c
```

### 2.1 「对比」按钮 = 独立的第二只篮子（不是自选分组）

- **自选** = 长期的、跨品类混合的、有分组标签的「我的观察池」；
- **对比** = **临时的、同品类的、有上限的**「这次要比的几个」（最多 5）。
- 两者互不写入：加入对比**不会**加入自选，反之亦然（与「设提醒不写自选」同一条纪律）。
- 按钮态三态：`＋ 对比`（未加入）/ `✓ 已加入对比`（已加入，点一下移出）/ 达上限时 `对比已满 5 个`（点击给引导）。
- 入口（第一期 4 个，按价值排）：① 产品详情页页头 `#action` 槽（与「已关注 / 提醒」并列）；② 自选行操作列；
  ③ 全局搜索结果行；④ 对比页自己的「+ 添加标的」。**重叠度抽屉**底部加一行「在对比页打开 →」（不做第二个对比入口）。

### 2.2 对比篮子（前端状态 + 云端偏好）

- 形状：`{ fund: string[], index: string[], manager: string[], etf: string[] }`，每桶 ≤5，去重保序；
  **跨品类不混比**（篮子按品类分桶，浮栏只显示当前上下文品类那一桶）。
- 存储：`localStorage` 即时生效 + `user_preferences` 云端同步（新键 `compare-basket`，登记进
  `frontend/src/api/preferenceKeys.ts`，走 `useSyncedPreference` 骨架）。不落库、不建表。
- 对比栏：底部 sticky 浮条，仅当当前品类桶 ≥1 时出现；显示 chip（带曲线色点，与对比页同色）+「开始对比（N）」+「清空」；
  N=1 时按钮写「再选 1 个」并禁用；N=5 时「+ 添加」置灰并提示「最多对比 5 个，先移除一只」。
- URL 可分享：`/compare/:assetType?symbols=a,b,c`，打开时以 URL 为准并回写篮子（这样把链接发给别人能直接打开同一组对比）。

## 3. 对比页骨架（共用框架，品类只换维度块）

```
PageHeaderBar「基金对比」        #action：口径（同类直比 / 跨类只比分位）、分享
├ 标的槽位行（N 张列卡 + 「+ 添加」）：色点 + 名称 + 代码/类型 + 移除
├ 口径条：区间 SegmentedControl（1月 / 3月 / 6月 / 1年 / 3年 / 5年 / 成立以来）+ 作用域（我的持有，可选）
├ ① 走势对比（归一化曲线：区间起点 = 100）
├ ② 区间收益（表）
├ ③ 风险调整（表，带方向 ↑/↓ 与「优 / 接近」）
├ ④ 持仓与集中（基金 / 经理：前十大 + 行业 + 重叠矩阵；指数：成分与权重）
├ ⑤ 费率（基金）
├ ⑥ 基础资料（成立、规模、公司、经理、评级；指数：估值 / 发布方 / 成分数）
└ 我的持有（有持仓且登录才出：持有金额 / 持有收益 / XIRR）
```

- **一项指标一行、一个标的一列**（行 = 指标 → 同一把尺子），列头吸附；≤5 列在 1280 下不横向滚动，
  窄屏（<640）整表横向滚动且**首列（指标名）sticky**；槽位卡横向滑动。
- **只用一张表的分组规则**：`业绩 → 风险 → 持仓 → 费用 → 资料`，与产品详情页的「表现 → 归因 → 风险 → 配置」动线同源。
- **图只有一个**（归一化走势，一图只回答一个问题）；其余一律表格（不看双轴、不画雷达）。
- 缺数一律「—」，不补 0；`comparison_basis`（同类绝对值 / 跨类只比分位）在口径条常驻（沿用 `fund_compare.CAVEATS` 口径）。

### 3.1 逐项「优 / 接近」标记（不做总分、不做胜出项数）

- 方向读权威表 `fund_risk_ranking.SORTABLE_METRICS`（服务端下发 `metric_directions`，前端不重抄）；
- 同一行内按方向归一后比较：差额 ≤ 阈值 → 「接近」（沿用重叠度抽屉的 5% 规则）；否则标「优」；
- **不做「胜出 N 项」汇总、不打分、不排序**。跨维度权重不同（夏普和费率不是一个量级），汇总只会制造假结论；
- 注意：`FundCompareDrawer` 现有的「胜出 N 项」与本节冲突 → **待拍板（D3）**：建议抽屉一并去掉汇总。

## 4. 各品类对比维度（P0 必做 / P1 可后补 / P2 需补数）

### 4.1 基金（P0）

| 块 | 维度 | 数据来源（已有） |
|---|---|---|
| 走势 | 归一化净值（1月/3月/6月/1年/3年/5年/成立以来） | `product_trend`（`/api/products/trend/`，acc_nav 优先） |
| 区间收益 | 近1周~近5年 / 今年以来 / 成立以来 | `fund_performance.build_fund_performance`（`intervals` 10 档） |
| 风险 | 年化波动、最大回撤、本轮回撤、夏普、索提诺、卡玛、溃疡指数、UPI、波回比、胜率 | `fund_risk_metrics` 快照（14 项，`caliber_version` + `basis='acc_nav'`） |
| 同类分位 | 每指标的同类百分位 | `fund_risk_ranking.peer_percentiles_for`（样本 <5 缺席） |
| 相对基准 | 业绩基准 + 超额收益 / 信息比率 / 上下行捕获 | `fund_performance` 的 `benchmark` 块（按 `fund_type` 映射，不解析自然语言） |
| 持仓 | 股票仓位、前十大集中度、前十大重仓并排、行业配置（csrc 前 5） | `fund_holdings_detail`（`fund_holdings` / `fund_industry_allocs`，`full` 优先） |
| 重叠 | 两两：jaccard / weighted_overlap / 共同重仓 | `holding_overlap._pair_detail`（口径不混算） |
| 风格 | 风格 DNA 标签、主导风格 | `manager_holdings.style_labels`、`Fund.dominant_style` |
| 费率 | 管理费 / 托管费 / 销售服务费 / 申购费阶梯 / 赎回费阶梯 | `fee_ratios` + `purchase_rules` + `redeem_rules`（`FundService.get_fund_fee_rates`） |
| 资料 | 成立日、规模、公司、现任经理、风险等级、晨星评级 | `fund_profile`（含 `morningstar_rating`） |
| 我的持有 | 持有金额 / 持有收益 / XIRR | `fund_compare._scoped_xirr`（family/ledger/portfolio 三级） |

**P1 / 平台特有（别人没有的，建议做进第一期）**：净值相关性矩阵（`analytics/correlation.pearson_correlation`，
现状只给组合内基金，对比页放宽到候选列表）、规模史 sparkline（`fund_scale_history`）、
规模暴增红旗（RF2，`analytics/scale_surge`）、A/C 份额平衡天数与年度持有成本（`fund_fee_ledger`）、
基金体检标签（`fund_checkup`）。

**P2（需补数）**：基金持有人结构（机构/个人占比）、基金经理换手率、定期报告观点/仓位判断、
港股/美股持仓并排（`fund_holdings` 已含但口径待核）、费率促销/折扣。

### 4.2 指数（P0，全部现成）

| 块 | 维度 | 数据来源 |
|---|---|---|
| 走势 | 归一化点位（同上区间） | `index_metrics._fetch_daily_series`（中证官网优先 / 腾讯兜底，TTL 缓存） |
| 区间收益 | m1 / m3 / m6 / ytd / y1 / y2 / y3 | `compute_period_returns`（自然月窗口，锚数据日） |
| 风险 | 年化波动率（近1年）、距近1年高点（回撤位置） | `compute_period_returns.volatility_y1`、`index_signals` 的 `drawdown_position` |
| 估值 | PE(TTM) / PB / 股息率 / PE 近5年分位 | `index_profile`（`index_valuations` + `index_valuation_baselines`，读路径现算） |
| 股债性价比 | ERP = 1/PE − 10Y 国债 | `index_signals`（`erp_signal`，月对齐） |
| 成分 | 成分股数、前十大权重合计、前十大权重并排、加权方式、发布机构/发布日 | `index_profile` + `index_weights`（中证/国证两路串联） |
| 关联 ETF | 「跟踪这个指数的 ETF」一跳（跟踪差 / 费率 / 规模） | `etf_compare`（`/api/products/index-etf-compare/`） |
| 简介 | 指数简介（折叠） | `index_profile.description` |

### 4.3 基金经理（P0 + 补齐）

已有 `manager_compare`（2–4 位）的四块：**卡片摘要 / 指标矩阵 + 同类分位 / 重仓重叠 / 风格漂移**。

| 块 | 维度 | 数据来源 | 状态 |
|---|---|---|---|
| 身份 | 公司、从业年限、在管规模、在管基金数 | `manager_profile`（`tenure_display` / `scale_display`） | 已有 |
| 代表作 | 代表作基金、任期、任期年化、是否共管 | `manager_representative`（与详情页同一判据） | 已有 |
| 业绩风险 | 同基金快照 14 项 + 同类分位 | `fund_compare._risk_snapshot` + `peer_percentiles_for` | 已有 |
| 风格 | 风格 DNA、风格漂移（月度序列 + 切换次数） | `manager_holdings.style_labels`、`_style_drift` | 已有 |
| 重仓 | 代表作前十大并排、两两重叠（jaccard / weighted） | `manager_compare._overlaps` | 已有 |
| 分年度收益 | 每年 `annual_yield` / `max_drawdown` / `return_rate` | `manager_profile_fof.fof_annual`（见基行事 MCP，平台公开 token、有 TTL 缓存） | **已有数据、未进对比接口** |
| 经理评分 | 华泰 7 维百分位 / 天天基金 1-3-5 年风险 | `manager_score`（`htbr` / `ttfund`） | **有条件**：需用户连接对应 provider，未连接整块不渲染 |
| 规模史 | 季频净资产 / 份额变化 | `manager_scale_trend` / `fund_scale_history` | P1 |
| 换手率 | `turnover` 序列 | 已在 `manager_profile_on_demand` payload 里，**未下发** | P1（补字段即可） |

**统一方式**：经理对比区块**搬进** `/compare/manager`（同一框架），详情页那个区块保留入口：
「横向对比 →」跳到对比页并把当前经理预置进篮子（复用同一篮子，避免两处状态）。

### 4.4 股票（第二期，先不做）

我的判断：**有意义，但不急，也不该按「全市场对比器」做**。
- 价值点：同行业 / 同指数成分内横向比（PE/PB 分位、ROE、营收增速、负债率、股息率、财务红旗）；
- 现有底座：`stock_profile`（区间行情）+ `stock_valuation_service`（万得 PE/PB 分位，**需用户触达**）+
  `stock_financial_service`（东财三表红旗，**需用户触达**）—— 只有「红旗清单」没有完整财务比率，做全市场要新增采集；
- 建议：**P2**，形态是「同行业股票对比」（入口挂在行业/指数成分页），而不是与基金/指数/经理并列的第四品类。
- 框架上**预留** `kind='stock'` 槽位（槽位行 + 指标表是通用的），后加品类只加一个 `blocks` 组装器。

## 5. 接口设计（重做「烂接口」）

### 5.1 问题

- 现有 `GET /api/funds/compare/` 是 **1:1 专属**（`fund_code_a` / `fund_code_b`），字段硬编码在服务层，
  再加维度只能继续往这个函数里堆；
- 经理对比是**另一个端点、另一套出参形状**（`managers[]` / `overlaps[]` / `same_type`…），前端两套渲染；
- 指数**没有**对比端点，只能前端拼三段（profile / returns / weights），会拿到「三块来自不同截止日」的页面。

### 5.2 新端点：`GET /api/products/compare/`（产品域，跨品类）

```
GET /api/products/compare/?type=fund&symbols=021179,017960,001470
          &range=1Y           （可选，只影响 trend 的返回窗口）
          &ledger_id= / &portfolio_id=  （可选，我的持有视角；与现有 1:1 同一套作用域）
```

统一信封（**行 × 列**，前后端一分，三个品类共用同一套渲染器）：

```jsonc
{
  "kind": "fund",                       // fund | index | manager
  "as_of": "2026-12-23",
  "columns": [{ "key": "021179", "name": "易方达产业机遇混合A", "code": "021179.OF",
                "type_label": "股票型", "badges": ["股票型", "晨星4星"] }],
  "basis": "absolute",                  // absolute | percentile（跨类风险块看同类分位）
  "trend": { "range": "1Y", "windows": ["1M","3M","6M","1Y","3Y","5Y"],
             "available": true, "reason": null,
             "series": [{ "key": "021179", "points": [["2026-01-02", 100.0], ...] }] },
  "blocks": [
    { "key": "returns", "title": "区间收益", "layout": "table", "caveats": [],
      "rows": [{ "key": "ret_1y", "label": "近1年", "unit": "%", "direction": "higher",
                 "values": [91.0, 21.61, 20.08], "verdict": ["best", "close", "close"] }] },
    { "key": "overlap", "title": "重仓重叠", "layout": "matrix", "caveats": [],
      "labels": ["易方达…", "招商…", "融通…"],
      "cells": [[null, 0.70, 0.56], [0.70, null, 0.56], [0.56, 0.56, null]] }
  ],
  "caveats": ["「—」表示口径不一致、样本不足或算不出，不是 0",
              "跨基金类型只比同类分位；同类基金才直比绝对值"],
  "sources": ["daily_worth / fund_risk_metrics / fund_holdings / fee_ratios"]
}
```

- `direction` / `verdict` **服务端算**（读 `SORTABLE_METRICS` 权威表，前端不重抄方向表，与 1:1 抽屉同一纪律）；
- 每块**独立降级**（块内缺数给 `null` + 可选 `reason`），**不拖垮整页**；
- `blocks[].caveats` 与顶层 `caveats` 同为必填数组（可为 `[]`）；`trend.available=false`
  时带 `reason`，前端只展示原因、不画空曲线；
- 跨基金类型时 `basis='percentile'`：风险块改用 `peer_percentiles_for` 同类分位（越大越好），
  其余块仍展示绝对值供参考但 `verdict` 全为 `null`（不拿绝对值跨类标优/接近）；
- 人数闸门：`symbols` 2–5 个（`manager` 2–4，见 D1），少于 2 或多于上限 → 400 带原因（不静默截断）；
- `type` 与任一 `symbol` 实际品类不符 → 400（同一品类才能比）；
- 现有 `/api/funds/compare/` **保留**（1:1 抽屉的接口契约不动），但内部改为复用同一套组装器，
  结束「两个端点两套口径」；待抽屉迁完再评估是否撤销。

### 5.3 为什么是「行 × 列」而不是「每个品类一个出参」

用户要求「共用一个框架，只是维度不同」——**框架 = 行×列**。品类只决定注入哪些 `blocks`（服务层按 `kind` 分派三份组装器），
前端渲染器只有一份（表 / 矩阵 / 曲线三种 layout）。新增品类 = 新增一个组装器 + 一个新 `kind`。

## 6. 空态 / 边界 / 合规

- 空态：0 个 → 引导搜索添加；1 个 → 「再选 1 个就能对比」；不同品类混选 → 拦在入口（按钮置灰 + 一行说明）；
- 超限：第 6 个 → toast「最多对比 5 只，先移除一只」，不静默丢弃；
- 缺数：一律「—」+ 口径问号（`BasisTip`）；样本不足的分位**缺席**而不是 0（`MIN_PEER_SAMPLE=5`）；
- 合规：只给事实，不给买卖建议、不打分、不排序；固定 `disclaimer='客观参考，非投资建议'`（延续 D112）；
- 作用域：「我的持有」块沿用 `family / ledger / portfolio` 三级（`ScopeBar` + `useAnalysisScope`），
  无持仓/未登录整块不渲染（不显示 0）。

## 7. 待拍板（D1–D10）

| # | 问题 | 我的建议 |
|---|---|---|
| D1 | 对比上限：基金/指数 5、经理 4 是否统一 | **基金/指数 5、经理保持 4**（经理列宽 = 公司 + 姓名，5 列在 1280 挤） |
| D2 | 对比篮子按品类分桶（不混比） | **是**；浮栏只显示当前品类那一桶 |
| D3 | 逐项「优 / 接近」标记 + 是否保留「胜出 N 项」 | **逐项标记保留、汇总去掉**（抽屉一并去掉，避免两处两套） |
| D4 | 「我的持有」块是否进对比页 | **进**（登录且有持仓才出），默认家庭作用域，页头可切 |
| D5 | 对比页是否独立路由 + 是否进侧边栏 | 独立路由 `/compare/:assetType`（**不进侧边栏**，属临时工具页） |
| D6 | 股票对比排期 | **第二期**，形态「同行业股票对比」而非全市场对比器 |
| D7 | 第一期维度取舍（P0 清单） | 见 §4 表格里的 P0；P1（相关性/规模史/A-C 成本）建议同批做（都是现成数据） |
| D8 | 「对比」入口放开到哪些位置 | 详情页页头 + 自选行 + 搜索结果 + 对比页「+ 添加」；重叠度抽屉只加一行跳转 |
| D9 | 基准相对指标（超额 / 信息比率 / 捕获率）是否进第一期 | **进**（`fund_performance` 已有 `benchmark` 块） |
| D10 | 补数优先级 | ① 基金机构/个人持有比例；② 经理换手率（已有 payload，下发即可）；③ 指数成分权重覆盖（中证/国证当前 ~58% 不覆盖）；④ 基金定期报告观点 |

## 8. 分期与验收（落地时）

- **一期**：对比篮子（存储/浮栏/入口）+ `/compare/:assetType`（fund / index / manager 三品类）+ 新端点 + 抽屉去掉汇总 + 抽屉跳转；
- **验收判据（草案）**：`test_compare_basket.py`（桶隔离 / 上限 / 去重保序）；`test_product_compare_service.py`
  （三品类组装器 + 2–5 闸门 + 跨类 percentile + 块级降级）；前端 `compareBasket.spec.ts` / `compareModel.spec.ts`
  （方向 / 接近阈值 / 缺数「—」/ 无「胜出」汇总）；真机走查三品类各一屏（1440 / 390 亮暗两套）。
- **回滚**：新端点与新页面均为新增文件，篮子只写 `user_preferences`，无表结构、无迁移。

## 9. 设计语言对齐

- 令牌全部取 `frontend/design.md`：`--bg-page #FDFBF7`、`--brand-700 #E34F38`、`--text-primary #2D2A24`、
  涨红跌绿 `--color-rise/--color-fall`、图表 8 色 `--chart-01..08`；
- 组件复用：`PageHeaderBar`（含 `#action`）、`CardBlock` + `SectionHeader`、`SegmentedControl`（区间/口径）、
  `BasisTip`（口径问号）、`RiseFallText`（涨跌数值）、`ProductDisplay`（标的单元格）、`SegmentedControl` 不手写 tablist；
- **不铺解释性文案**：口径与公式一律进 `BasisTip` / `SectionHeader info`（`guard_inline_formula_copy` 纪律）。
