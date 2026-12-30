---
title: 统一对比页体验复盘与改造方案（2026-12-25）
---

# 统一对比页体验复盘与改造方案

> 源：2026-12-25 用户真机走查（3 张截图 + 11 条问题）。
> 状态：**D1–D4 已拍板并按建议实现**（2026-12-25 同日）；用户补充要求「表头不得让用户以为对比的是回撤」⇒
> 分位态行名附「同类分位」标签、吸顶条附「按同类分位比较」徽标、主行是分位（判优对象）、次行「实际 …」为绝对值参考。
> 配套设计：`docs/design/fund-compare-design.md` §10（本文 §10.7「整页刷新核查：无需改动」结论被本文 §2.2 推翻）。

## 0. 一句话结论

**不是算错，是呈现错**：跨类型对比时风险块把「同类分位」当成「指标绝对值」显示（行名 + `%` + 「优」），
才出现「回撤 61.30% 优」「夏普 71%」这种读法；其余体验问题（TOC 遮挡与高亮不动、切区间整页闪白、
吸顶名与表格列错位、首列过宽、重仓/经理不可点）都能在现有组件与数据契约上收口，**不需要新表、不需要新数据源**。

---

## 1. 「回撤大的反而最优？」——分位口径实证

先问一个更根本的问题：截图 1 里「本轮回撤 61.30% 优」的那格 `61.30%`，**是回撤幅度，还是排名百分位？**

答案是后者。证据链：

| 环节 | 代码位置 | 事实 |
|---|---|---|
| 何时切换到分位 | `backend/app/services/product/product_compare.py:183-188`、`:346-354` | 所选基金的 `fund_type_id` 不全相同（截图里 4 只股票型 + 1 只混合型）⇒ `basis='percentile'`，调 `peer_percentiles_for` |
| 分位块怎么填值 | `backend/app/services/product/product_compare.py:191-216` | `basis=='percentile'` 时**整块替换**：`RISK_ROWS` 每行都填分位数，单位仍写 `'%'`，方向一律 `'higher'`，`verdict` 在分位上算 |
| 分位怎么算 | `backend/app/services/fund/fund_peer_rank.py:63-72`、`:103-115` | `percentile_rank` = 同类样本中「优于本值」的反面：`below / len(samples) × 100`；对「越小越好」的指标先乘 `-1` |
| 回撤存什么符号 | `backend/app/services/fund/fund_risk_ranking.py:36-49` | `max_drawdown` / `current_drawdown` 记为**负数**（`-8` 优于 `-25`），`sign=1.0` ⇒ 回撤越浅，分位越高 |

所以：

- 「本轮回撤 **61.30% 优**」= 这只基金的本轮回撤**优于 61.3% 的同类基金**，不是「回撤 61.3% 还评优」；
- 「年化波动 **35.50% 优**」= 波动优于 35.5% 同类（其实低于中位数，只是三只对比标的里分位最高），
  标「优」是**对比集合内相对最优**，不是「同类优秀」；
- 「夏普 **71%**」「卡玛 **73.30%**」同理，全是同类分位，不是夏普比率 0.71。

**结论**：算法没错，是 UI 把分位装进了绝对值的外壳（行名不变、单位仍 `%`、无「同类分位」字样），
用户的信任感损失完全由呈现引起。另有一个并存缺口：`peer_percentiles_for` 的 `metrics` 只有 9 项
（`fund_risk_ranking.py:322-330`），而 `RISK_ROWS` 有 11 项 ⇒ `年化收益` / `胜率` / `溃疡指数` 在分位态恒为「—」
（截图 1 中 `年化收益`、`溃疡指数` 整行「—」与此吻合）。

---

## 2. 逐条问题 → 根因 → 改造方案

### 2.1 TOC 遮挡、滚动时高亮不动、只能点击；复用封装组件

**实证根因**（`frontend/src/views/compare/components/CompareToc.vue`）：

1. `:99-109` `position: fixed; top: 50%; right: var(--space-3)`，**不占文档流** ⇒ 悬在右侧内容上直接遮挡截图 2/3 的表格与 TOC 文字；
2. `:76` `window.addEventListener("scroll", onScroll, { passive: true })` —— `scroll` 不冒泡，
   本仓 `fixedHeader` 下真正的滚动宿主是 `.app-main .el-scrollbar__wrap` ⇒ `onScroll` 根本不触发，高亮永远停在首项；
3. `:55` 判据 `el.getBoundingClientRect().top <= 96` 无视吸顶工具栏与 `.compare-metrics__sticky` 高度。

**方案：删掉自造的 `CompareToc.vue`，接现有封装 `usePageNav` + `PageTocMenu`。**

- 先例：`frontend/src/views/explore/exploreView/ExploreDetailToc.vue` 全量复用 `usePageNav` + `PageTocMenu`（PR #4097 刚落地）；
- `usePageNav.ts:429-432` 用 `document.addEventListener("scroll", ..., { capture: true })` 捕获任意宿主滚动，
  `:221-252` 含定位线容差、触底兜底、pin 与用户接管；
- `PageTocMenu/index.vue:241-257` 默认收在页头 `#action` 槽，滚出后转右上角悬浮胶囊（不占正文宽、不遮表），
  按钮常显当前所在节名 ⇒ 用户不用一列常驻目录也知道「现在在哪」；
- 锚点按 `usePageNav` 契约改 `nav-*` 前缀（`compare-trend` → `nav-trend`，`compare-block-<key>` → `nav-block-<key>`），
  `resolveLabel` 动态读 `block.title`（区块随品类/降级变化，不写静态 labels 表）；
- **吸顶条遮挡补正**：`scrollGeometry.ts:87-91` 的 `spyLine()` 为「滚动容器顶沿 + 8」，
  而 `.compare-metrics__sticky`（`compare-page.scss:28-43`）吸顶在 `top: 0` 且高约 40px。
  对 `nav-block-*` 锚点加 `scroll-margin-top: calc(var(--compare-sticky-h) + 8px)` 或在 `usePageNav` 增加定位线增量选项，
  避免点目录后区块标题被吸顶条压住；`nav-trend` 保持原定位线。

### 2.2 切走势区间「整个页面刷新」——真因不是路由刷新

**先纠正 §10.7 的结论**：它说「三处跳转均走 vue-router，没有 `location.href`/`reload` ⇒ 无需改动」，
这个核查只排除了**浏览器整页重载**，漏掉了用户真正感知到的**整页骨架屏闪白 + 双倍请求**。

证据（`frontend/src/views/compare/index.vue`）：

- `:35` `<PageSkeleton v-if="loading" ...>` 与 `:61` `<template v-else-if="result">` 互斥；
- `:250` `load()` 一开始即 `loading.value = true` ⇒ 点「1年/3年」的瞬间整页（槽位、口径条、走势、全部指标块）卸载换成骨架；
- `:271-274` `onRangeChange` 调了一次 `load()`，`:297-301` 的 `watch([kind, symbols, range])` 又调一次 ⇒ **一次点击发两次全量请求**；
- 而后端 `range_key` 只影响走势与一条 caveat：`product_compare.py:368-374`（`_fund_trend`）、`:515-516`（指数 caveat）；
  所有 `blocks[]` 与 range 无关。

**方案：走势区间改为局部增量拉取。**

1. 后端在 `compare_views.py` 新增只读端点 `GET /api/products/compare/trend/`（复用 `build_compare_trend`，
   抽自 `product_compare.py:391-399 / :493-501 / product_compare_manager.py:220-235`），
   只返回 `{ range, trend, caveats_delta }`；或在现有端点加 `?only=trend` 开关（**推荐独立端点**，视图厚度与契约都更清晰）；
2. 前端 `onRangeChange` 只置 `trendLoading` 局部态，调用 `getProductCompareTrend(...)`，
   成功后仅替换 `result.value.trend`（必要时替换 ALL caveat），**不置 `loading`、不重建 `blocks[]`**；
3. `watch` 从 `[kind, symbols, range]` 收窄为 `[kind, symbols]`，消除双请求；
   加请求序号（或 `AbortController`）防快速连点导致旧响应覆盖新区间。

### 2.3 吸顶名称与表格列对不上；首列过宽

**实证根因**：

- 吸顶条 `compare-page.scss:52-65` 是 `display: flex; flex-wrap: wrap` 的名称流，按文字宽度排布；
- 各表 `CompareBlockCard.vue:181-184` 是 `colgroup` 首列 `26%` + 其余等分（`table-layout: fixed`）。
  两套几何毫无关联 ⇒ 宽屏下截图 3 中「5 个名称挤在右侧」与「5 列数字均分」必然错位；
- 首列 `26%` 在 1200px 内容宽下约 312px，确实挤占数据列；用户读表时无法确认哪一列属于哪个产品。

**方案：一份列宽变量驱动吸顶条与全部表格。**

```scss
/* compare-page.scss */
.compare-metrics { --compare-label-col: clamp(120px, 14vw, 176px); }
.compare-metrics__sticky,
.compare-metrics__grid {
  display: grid;
  grid-template-columns: var(--compare-label-col) repeat(var(--compare-cols), minmax(0, 1fr));
}
```

- 吸顶条第一格是块标题（替代现 `:99-101` 并排标题），后面 N 格是色点 + 名称，
  每格 `min-width: 0` + 名称省略/折行，与下方表格列**一格对一列**；
- `CompareBlockCard.vue:53-56` 的 `colgroup` 首列改 `width: var(--compare-label-col)`，其余列 `auto`
  （`table-layout: fixed` 下自动等分剩余宽度）；matrix 块同样用该变量；
- 对齐前提：吸顶条与各 `CardBlock` 内表格容器的**左右内边距一致**（现吸顶条 `padding: var(--space-2) var(--space-3)`
  与 `CardBlock` 内边距不同，须统一到同一 token，真机量 rect 验证）；
- 窄屏（表格出现横向滚动时）：吸顶条与表格共享 `min-width` 并横向滚动同步；或直接窄屏隐藏吸顶条名称行、
  保留各表首列 sticky（`@include bp.below("md")`），避免两套横滚不同步。

### 2.4 风险与同类分位：分位为主、绝对值为「实际 …」参考（表头防误读）

对应「夏普只显示 71%，会让人以为夏普是 71%」与「表头让用户以为对比的是回撤」：

- `basis='percentile'` 时 `_fund_risk_block` 下发 `compare_on='percentile'`、每行 `reference_values`（绝对值）与 `values`（分位）：
  - **行名旁显式标签「同类分位」**，吸顶条标题附「按同类分位比较」徽标；
  - **主行 = 同类分位 + 「优」**（verdict 只按分位算，沿用「跨类只比分位」纪律）；
  - **次行 = `实际 -18.40%`**（指标绝对值，仅作参考、不判优；分位缺数时仍保留该参考行）。
  如此「优」永远贴在分位数字上，不会贴着 `-18.40%` 或「61.30% 回撤」出现；
- `basis='absolute'` 时布局不变；
- 块 caveat 明确「被比较与判优的是同类分位（行名旁标「同类分位」，次行「实际 …」为绝对值仅作参考）」；
- `peer_percentiles_for` 的 `metrics` 缺 `annual_return` / `win_rate` / `ulcer_index` 三项（冻结体量基线内未扩），
  分位态这三行如实显示「—」+「实际 …」参考行，不补 0、不造分位。

### 2.5 持仓与集中：股票名在上、占比在下、新标签页打开

**实证**：`product_compare.py:253-263` 把 `f'{name} {ratio:.2f}%'` 拼成单个字符串塞进 `_facts_row` ⇒
既无链接，也无法稳定拆成两行（小屏换行位置随机，正是用户说的「有的数字和名称是一列、有的是两列」）。
而 `fund_holdings_detail.py:165-167` 已下发 `stock_code`；站内个股详情路由工具
`frontend/src/utils/stockRoute.ts` 已收口前缀规则（6 位沪/深可跳，北交所/港股返回空串降级纯文本）。

**方案：扩展单元格契约 `CompareTableRow` 增加可选 `cell_parts`**（与 `values` 同长，供富文本单元格）：

```ts
export interface CompareCellPart {
  label: string;              // 股票名 / 经理名
  sub?: string | null;        // 占比 "9.87%"（下一行）
  link?: CompareLink | null;  // { asset_type: 'stock', symbol: 'SH600519' }
}
```

- `_fund_holdings_block` 对 `holding_1..10` 行下发 `cell_parts`，`label=stock_name`、`sub=f'{ratio:.2f}%'`、
  `link` 由 `stock_code` 经后端同口径前缀规则生成（或下发裸码由前端 `stockDetailRoute` 转换，**推荐后者**，
  与 `ProductHoldingSection.vue:88` / `ManagerHoldings.vue:13` 单一权威一致）；
- `CompareBlockCard` 对有 `cell_parts[i]` 的单元格渲染「上：可点股票名（`RouterLink target="_blank" rel="noopener noreferrer"`）／下：占比」，
  小屏同一结构，不再出现数字与名称混排；
- 打不开的标的（港股/北交所/无代码）渲染纯文本名 + 占比，不给 hover 暗示。

### 2.6 基础资料「现任经理」可点击跳转

**实证**：`product_compare.py:302-306` 把经理名 `' / '.join(...)` 拼成纯文本；
`fund_profile.py:68-80` 的 `managers[]` 已带 `mgr_code`；`productRoute({ assetType: 'manager', symbol })` 已支持经理详情页。

**方案**：与 §2.5 共用 `cell_parts` 契约 —— 每位经理一个 `part`（`label=name`、`link={asset_type:'manager', symbol: mgr_code}`），
多经理并排以 ` / ` 分隔，均为新标签页打开；无 `mgr_code` 降级纯文本。

### 2.7 A/C 平衡天数要不要接入？

**实证结论：对比页和详情页都已经接入，不需要新接口。**

| 位置 | 证据 | 状态 |
|---|---|---|
| 计算口径 | `backend/app/services/fund/fund_fee_ledger.py:91-101` `ac_balance_days` = 折后申购费 / 销售服务费 × 365 | 本地按 `fee_ratios` + `purchase_rules` 计算，**不来自 FundFOF 新接口** |
| 对比页 | `backend/app/services/product/product_compare.py:274-289` `_fund_fee_block` → `费率` 块 `A/C 平衡天数` 行 | **已接入** |
| 产品详情页 | `frontend/src/views/product/components/diagnosisSection/DiagnosisFeePanel.vue:44` → `基金体检 → 持有成本账` | **已接入** |
| 详情页「基金资料」费率格 | `ProductFundSection.vue:186-227` + `FundFeeGuide.vue` | 仅展示申购/赎回首档与科普，未放 A/C 平衡天数 |

建议：**不新增后端接口**；若要让详情页「基金资料」费率格也能直接看到，复用 `fund_diagnosis` 已下发的
`fee_ledger.ac_balance.balance_days` 做一个展示位即可（不重复计算、不新增口径）。
对比页 `费率` 块的缺数原因目前只给「—」，建议按 `DiagnosisFeePanel` 的 `acBalanceReason` 补 `BasisTip` 说明
（如「该份额无销售服务费，A/C 平衡不适用」）。

---

## 3. 验收判据（机器化 + 真机）

1. 分位展示：`test_product_compare.py` 断言 `basis='percentile'` 时风险行同时带 `absolute` + `percentile`，
   caveat 含「优指对比集内分位最高」；前端 `compareModel.spec.ts` 断言次行显示 `同类分位`。
2. 区间切换：`compareUxWiring.spec.ts` 钉住 `watch` 不含 `range`、`onRangeChange` 不置 `loading`；
   Playwright（Edge）录请求：点「3年」只发 1 次 `/compare/trend/`，无骨架屏出现、指标块 DOM 节点不重建。
3. TOC：删除 `CompareToc.vue` 后 `usePageNav` + `PageTocMenu` 接线断言；
   Playwright 在 `.el-scrollbar__wrap` 上渐进滚动，断言当前节标签随滚动变化且 `elementFromPoint` 不命中 TOC 遮挡内容。
4. 列对齐：1440px 下量 `.compare-metrics__col` 与对应 `td` 的 `getBoundingClientRect().left/width`，
   误差 ≤ 1px；首列宽度 ≤ 176px；390px 无横向溢出或横滚同步。
5. 内链：`_fund_holdings_block` / `_fund_profile_block` 单测断言 `cell_parts[].link`；
   Playwright 点股票名与经理名断言 `target="_blank"`、URL 分别命中 `/product/stock/...` 与 `/product/manager/...`。

## 4. 门禁与回滚

- 仅改对比页前后端与 `usePageNav` 的锚点接线；不动 `fund_risk_ranking` / `fund_fee_ledger` 的算法口径；
- 前端 `pnpm typecheck` + `check_vue_size --threshold 400 --mode fail --baseline scripts/vue-size-baseline.json`
  + `check_view_thickness` + `eslint/prettier/stylelint`；后端 `pytest backend/tests/services/test_product_compare.py -p no:xdist -q` + `guard_service_size`；
- 改动在独立 worktree，按 `scripts/pr_create_checked.mjs` 过四问闸门后自动开 PR 合入 `dev`；回滚=revert 单个 PR，无迁移、无表结构变化。

## 5. 待拍板

| # | 决策点 | 建议 |
|---|---|---|
| D1 | 分位态单元格：绝对值 + 分位同格两行，还是拆成「风险指标」/「同类分位」两个块？ | **已定同格两行**：分位为主行（判优）、绝对值为「实际 …」参考行；行名附「同类分位」标签 |
| D2 | 窄屏吸顶条：与表格同步横滚，还是隐藏名称行？ | **已定窄屏隐藏吸顶条名称行**（各表首列已 sticky），避免两套横滚不同步 |
| D3 | 详情页「基金资料」费率格是否补 A/C 平衡天数展示位？ | **已定补**（复用已有 `fee_ledger`），不新增接口；本次一并落地 |
| D4 | 股票点击目标：站内个股详情新标签页，还是外部财经站？ | **已定站内个股详情 `stockDetailRoute` + `target="_blank"`**（与 `ProductHoldingSection` 同源） |

## 6. 落地记录（2026-12-25）

- 后端：`product_compare.py`（`compare_on` / `reference_values` / `cell_parts` / `build_compare_trend`）、
  `product_compare_manager.py`（`build_manager_trend`）、`compare_views.py`（`GET /api/products/compare/trend/`），
  `docs/spec/api.md` 396 端点；单测 37 + 10 passed。
- 前端：`usePageNav` 增 `resolveLineOffset`（吸顶条 48px 让位）；`index.vue` 接 `PageTocMenu` + 走势局部拉取 +
  grid 吸顶条；`CompareCell.vue` 收口三类单元格；`CompareBlockCard.vue` 共享 `--compare-label-col`；
  删除 `CompareToc.vue`；`compare-page.scss` 右侧预留 164px 目录槽并窄屏隐藏吸顶名称行。
- Edge 真机（1440，5 只跨类型基金）：吸顶 6 列与表格 6 列最大偏差 **0.05px**、首列 **176px**；
  目录随滚动高亮（走势对比 → 风险与同类分位）且不遮列；切「3年」仅 1 次 `/compare/trend/` 请求、
  表格 DOM 未重建、无骨架屏；41 个股票名与 5 个经理名新标签页内链；零 pageerror。
- D3 同批落地：`fund_profile._fee_rates_of` 透传 `ac_balance_days` / `ac_balance_reason`（同源 `fund_fee_ledger`，不重算）；
  `ProductFundSection.vue` 费率格补「A/C 平衡天数」，有值显示「X 天」，缺数降级「—」+ 问号原因；
  对比页 `费率` 块 `A/C 平衡天数` 行补同源 `tip` 问号；后端 63 + 前端 21 单测通过。
