---
title: 经理页「在管基金同质性」重构与页内口径说明归位（2026-12-25）
---

# 经理页「在管基金同质性」重构与页内口径说明归位

> 源：2026-12-25 用户走查截图（马牧青 `7dcb1c43141b` 的「在管基金同质性」列表）+ 4 条诉求。
> 状态：**方案定稿，本 PR 实施**。

## 1. 现状实证：三个指标到底是不是一回事

| 位置 | 数据源 | 算法 | 样本池 | 最小共同交易日 | 呈现 |
|---|---|---|---|---|---|
| 经理页「在管基金同质度」 | `backend/app/services/manager/manager_deep_analysis.py:446-474` → `manager_returns.py:194-224` | **本地自算** Pearson（累计净值优先、单位净值兜底，日收益按日期交集配对） | 经理名下在管 + 曾管全部基金（含 A/C 份额），最多 20 只 | 250（不足标 `sample_short`，数值照给） | 6 行纯文本列表，只显示 6 位基金代码 |
| 投资复盘「持仓相关性」 | `backend/app/services/analytics/correlation.py` → `HoldingCorrelationPanel.vue` / `HoldingCorrelationMatrix.vue` | **本地自算** Pearson（复用 `var._daily_returns`） | 用户持仓基金 | 60（不足不出数，标原因） | 基金名称为行、序号为列的相关性矩阵 + 分档染色 |
| 投资复盘「持仓重叠度」 | `backend/app/services/holding/holding_overlap.py` → `HoldingOverlapPanel.vue` | **本地自算** 重仓股加权/集合重叠；同基金 A/C 份额归为 `same-series` 不参与阈值判定 | 用户持仓基金 | — | `SegmentedControl` 列表 / 矩阵双视图 |

**结论**：
1. 「在管基金同质性」与「持仓相关性」是**同一类指标**（净值日收益 Pearson），只是样本池与阈值不同；
   「持仓重叠度」是**不同指标**（重仓股是否重合），但它的「列表 / 矩阵」双视图与 A/C 份额隔离值得复用。
2. 三者全部本地自算，无上游第三方指标。
3. 实库验证（马牧青 `7dcb1c43141b`）：

| 代码 | 基金名 |
|---|---|
| 000547 | 建信健康民生混合A |
| 004683 | 建信高端医疗股票A |
| 016352 | 建信高端医疗股票C |
| 008923 | 建信医疗健康行业股票A |
| 008924 | 建信医疗健康行业股票C |

截图里 `0.94 高度同质` 就是 004683/016352 的 A/C 对，`— 样本不足` 是 008923/008924 的 A/C 对。
A/C 天然高相关是**份额结构事实**，不是「同一经理两只产品同质」的投资结论。

## 2. 改造方案

### 2.1 后端：份额去重 + 名称下发（新增 `services/manager/manager_correlation.py`）

- `_correlation_block` 逻辑下沉到新模块，冻结文件 `manager_deep_analysis.py` 行数只减不增。
- 用 `Fund.name` + `company_id` 识别同基金不同份额：剥离结尾份额类别后缀（`A/C/E/I/H/O/R` 及 `X类`/`（X类）` 形态），得到基础名；同公司 + 同基础名视为同一只基金，只保留一只代表（优先 A 类，其次净值点数多者，再次代码升序），其余不进入两两配对。
- 响应新增：
  - `funds: [{code, name}]`（按 `codes` 同序，缺名降级为代码）；
  - `share_class_groups: [{base_name, kept_code, excluded_codes}]`（如实披露排除了哪些份额）；
  - `basis` 更新为「近 1 年累计净值日收益两两 Pearson 相关；同一基金不同份额（A/C 等）不互相比对；共同交易日 < 250 标样本不足但照给数值」。
- 兼容保留 `codes` / `pairs` / `insufficient` / `min_sample_days` / `truncated_funds` / `window`。

### 2.2 前端：矩阵 + 列表双视图（`DeepCorrelation.vue` + `deepModel.ts`）

- 标题 `在管基金同质性` 挂 `BasisTip` 口径说明；删掉表格下方常驻的「相关系数高说明……」和「另有 N 对未展示」段落。
- `SegmentedControl` 切换（默认矩阵）：
  - **矩阵**：行列为**基金名称**（与 `HoldingCorrelationMatrix` 同构：行头全名 + 序号，列头序号 + `title` 全名）；对角线自比 `—`；上下三角同值；单元格按强度分档用**中性墨色/品牌浅底**递进（相关性是强度不是好坏，不涂涨跌红绿），`title` 给出「A 与 B：0.94 · 共同交易日 243 天 · 样本不足」。
  - **列表**：`基金 A / 基金 B / ρ / 强度 / 共同交易日`，不再截断前 6 对，按 ρ 降序；表头挂 `BasisTip`。
- 份额去重披露：仅当 `share_class_groups.length > 0` 时显示一行短元信息「已排除 N 组同基金份额（A/C）不互相对比」，问号展开具体分组。
- 纯展示派生抽到 `deepModel.ts`（`correlationMatrixModel`），配单测。

### 2.3 全页口径说明归位（常驻页脚 → 表头 / 指标标签 `BasisTip`）

遵循 `BasisTip/index.vue` 与 `guard_inline_formula_copy.py` 的既有纪律（数字先自解释，解释进悬停）：

| 组件 | 移除的常驻文字 | 归位 |
|---|---|---|
| `DeepScaleTrend.vue` | `<p class="dstrend__note">{{ block.basis }}</p>`（规模=…；滚动 α=…；净流入=…） | 表头 `净资产(亿)` / `滚动 α` / `份额净流入` / `报告期` 各自 `BasisTip` |
| `DeepScale.vue` | `<p class="dscale__note">{{ block.basis }}</p>` | 三张指标卡标签各自 `BasisTip` |
| `DeepHoldings.vue` | `<p class="dhold__foot">{{ block.basis_note }}</p>`、`<p class="dhold__note">{{ block.concentration_note }}</p>` | 表头 `同期涨幅` / `基准同期` / `超额` 与「前十大集中度趋势」标题 `BasisTip` |
| `DeepFactor.vue` | 「暴露为回归系数（β），不是收益贡献」 | 区块标题 `BasisTip`；保留 R² / 样本数作为数据 |
| `DeepQuadrant.vue` | 「月均超额为「该基金 − 偏股混合型基金指数」。均值与胜率必须一起看……」 | 区块标题 `BasisTip` |
| `DeepCorrelation.vue` | 下方两行解释 | 标题 `BasisTip` + 表头 `BasisTip` |
| `ManagerDeepAnalysis.vue` | 底部 `口径：市场腿为…；算法版本…` | 因子腿定义归入 `因子腿` 标签 `BasisTip`；算法版本/缓存保留为顶部一行轻量元信息 |

**不动**：`ManagerFundList.vue`（origin/dev 已把规模/股票仓位说明移入表头）、`ManagerRepresentative.vue`（已在标题挂 tooltip）、
`ManagerScoreRadar.vue` / `ManagerScoreTtfund.vue`（数据截止与来源署名，属出处披露而非口径公式）、
`ManagerHoldings.vue` 报告期数据行、`DeepDrawdown.vue` 锚点事实叙事、`DeepSayDo.vue` 出处标注（强制出处，不得省略）。

## 3. 验收判据

1. 后端新增用例：A/C 份额对不出现在 `pairs`；`funds` 带中文名；`share_class_groups` 如实列出被排除份额；其他测试不回归。
2. 前端 `deepModel.spec.ts` 覆盖矩阵对称、对角线、样本不足文案、名称回退。
3. 前端源码判据：`DeepScaleTrend.vue` / `DeepScale.vue` / `DeepHoldings.vue` 均不再常驻 `block.basis` / `block.basis_note` / `block.concentration_note` 文本节点；`DeepCorrelation.vue` 不再出现裸 `pair.a / pair.b` 代码对。
4. 真机（Edge）：马牧青详情页相关性矩阵显示基金名而非编码，A/C 不互相对比；悬停表头 ⓘ 可见口径；无 pageerror。
5. 门禁：pytest、vue-tsc、eslint/prettier/stylelint、三守卫、`guard_inline_formula_copy.py`、API 约定全绿。

## 4. 风险与替代

- **份额识别风险**：仅凭名称剥离后缀存在极小概率误合并不同基金；限制「同公司 + 同基础名 + 至少一侧带显式份额后缀」，且仅在相关性块使用，不污染账本/持仓。替代方案是按 `corr ≥ 0.999` 数值判重，但新基金样本不足时不可靠，故不采用。
- **名称为空降级**：`Fund.name` 非空约束，理论上均有名称；兜底显示代码并在 tooltip 标注。
- **回滚**：纯展示 + 派生结果缓存失效（指纹含 `ALGO_VERSION`，需 bump 以刷新旧缓存）；revert 单个 PR 即可，无迁移。
