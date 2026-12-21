# 对账工作台首屏信息密度与文案去重方案（评审稿）

- 日期：2026-12-21
- 状态：**已评审通过并落地（2026-12-21）**。判据见 §2，落地代码在 worktree `D:/codes/fm-recon-ux`（分支 `fix/recon-ux-density`）。
- 范围：五个已实证的问题——① 横幅标题重复；② 「去核对」整页跳转；③ 三横幅占满首屏；④ 批次下拉禁用占位；⑤ 待办卡片文案三层重复。
- 决策收口：本文确立的判据一经评审通过即写入 `docs/spec/decisions.md`，**除非出现本文 §6「才允许改」列出的新状况，否则不再逐处重新决策**。

---

## 0. 落地阻塞已解除（2026-12-21）

评审时 `D:` 盘 98G 已用尽，`git status` 报 `sha1 file '.git/index.lock' write error. Out of diskspace`。
用户授权后删除 21 个已合并 worktree（未合并分支全部保留），磁盘恢复到数 GB，`add`/`commit` 已正常。本轮未删项目内任何源码文件。

---

## 1. 五个问题的实证清单

| # | 用户现象 | 代码事实（file:line） | 定性 |
|---|---|---|---|
| ① | "还有 18 只…"和"份额与流水不自洽 · 18 条"重复 | `ShareIntegrityPanel.vue:17` 折叠态标题 + `:26-28` 展开态 `<h3>`；分红面板同款（`:14`/`:24`） | 同一组件两态各说一遍 |
| ② | 点"去核对"跳到交易流水页，中断操作 | `index.vue:321-328` 两个 handler 均 `goTo('/transactions?symbol=...')` 整页跳转 | 交互层错误：离开对账现场 |
| ③ | 三个横幅占满首屏，信息密度低 | `index.vue:25-57` 平铺 `ReconActionHero`/`ReconDraftSummary`/`ShareIntegrityPanel`/`DividendBuyEvidencePanel` | 无信息层级，主行动与只读线索平起平坐 |
| ④ | "来自全部导入"点不动 | `ReconQueueFilter.vue:28` `:disabled="batchOptions.length === 0"`；选项来自 `reconQueue.ts:569` 的带 `batchId` 待办；当前视图无批次号 ⇒ 禁用 | 无选项时禁用占位，而非不渲染 |
| ⑤ | 每张卡片重复"没有可对照的流水，核对不了"+"对着交割单核对一下" | `reconLabels.ts:20`（summary）、`reconQueue.ts:174`（stateReason，域B），`ReconQueueCard.vue:39` 渲染；筛选条 `reconTasks.ts:40` 已说同一件事 | 一处信息在三层各说一遍 |

**共同根因**：同一信息在「筛选条 / 卡片 / 抽屉」三个层级各说一遍，且没有按「列表要密度、抽屉要完整」分层。

---

## 2. 判据（评审通过后写死，不在渲染处重复决策）

### 2.1 文案分层原则：一处信息只说一次

| 层级 | 职责 | 放什么 |
|---|---|---|
| 筛选条 | 回答"这类问题是什么、怎么核" | 任务定义（what），常驻，不依赖选中 chip |
| 列表卡片 | 回答"是哪一笔、差多少、现在能不能处理" | 对象 + 数字诊断 + **特有原因**；**不放通用指引** |
| 抽屉 | 回答"完整原委 + 所有可选动作" | 完整叙述 + stateReason 全文 |

### 2.2 `stateReason` 二分（关键——不能一刀切删）

`stateReason` 同时被 `ReconItemAction.vue:83`、`ReconQueueDetail.vue:269` 用在抽屉里，回答"为什么现在不能一键处理"。所以：

- **通用行动指引**（每张都一样、信息密度为 0）：域 B `reconQueue.ts:174`、域 A `:201`、域 D `:227` → **卡片不渲染**，交给筛选条；抽屉保留。
- **特有原因**（不能删）：域 E 税率 `:282`、悬空组阶段 `:388`、"缺的是持仓行" `:442` → 卡片保留。

**收口方式**：在 `reconQueue.ts` 的 `ReconQueueItem` 类型上加 `stateReasonScope: 'list' | 'drawer' | 'both'`（命名待评审），构建时标一次，渲染时只读，不在 `ReconQueueCard.vue` 里按 task 再判一遍。

### 2.3 锚点/状态机约束（沿用 D182 决策，本轮不重开）

- 抽屉开合只是 `open` 布尔，无状态转移/事件/时序 ⇒ **不引入状态机**。
- 本轮判据是只读 UI 分层，与 D182 的 `cleared_anchor_exempts_flow_check` 无关，不触碰后端。

---

## 3. 逐项方案

### 3.1 横幅标题重复 → 一处信息只说一次

- `ShareIntegrityPanel.vue` 展开后删掉 `:26-28` 的重复 `<h3>`，折叠按钮那行（`:17` + `:20` 的"去核对/收起"）本身就是标题；`:29-33` 的说明段改为承载"这是什么/怎么修"的唯一叙述。
- `DividendBuyEvidencePanel.vue` 同款处理（`:14` / `:24`）。
- 判据：每个面板**只有一个标题节点**，展开态与折叠态共享，不再各写一份。

### 3.2 "去核对"跳转 → 就地抽屉（落地时修正了路径）

**用户判断正确**：`index.vue:321-328` 整页跳转中断操作链，且"跳过去只看不修"不算解决。目标是就地看 + 就地修。

**评审时的假设被实测推翻**：原推荐路径 A（补 `getPosition(id)` API 喂 `PositionTransactionsDrawer`）落地前验证发现——该抽屉依赖完整 `positionData`（含 asset_type/type_label/成本/XIRR/账本上下文），后端**没有单条详情 API**，复用要新建路由 + 碰冻结文件，成本高。

**实测找到更优路径**：对账工作台**已有** `ReconInvestmentTrail.vue`（`ReconQueueDetail.vue:33` 的抽屉第②段）——它按 `symbol + ledgerId` 取数、复用全站唯一 `TransactionTable`、自带行内编辑/删除，props 正好匹配面板 item 的 `symbol/name/ledger_id`。

**实际落地（2026-12-21）**：新建 `ReconTrailDrawer.vue` 包一层 el-drawer + 复用 `ReconInvestmentTrail`；两个面板的 `@go-transactions` 从 `goTo('/transactions?symbol=')` 改为 `openTrailDrawer`；改完走 `reload("trail")`（先跑域 B 对账再重拉各域）。**零后端改动、零新 API、零第二套流水实现**。这符合评审稿"禁止第二套实现"的约定，比路径 A 更干净。

### 3.3 三横幅占满首屏 → 已部分实现，剩余部分不落地

**实测修正**：
- `ReconActionHero` 的 CSS 注释与实现显示它**早已压成一行**（`display:flex; flex-wrap:wrap`，标题用 `--text-body` 而非大字号）——评审稿写作时误判为"大块头"。这条已实现，无需再改。
- `ShareIntegrityPanel` / `DividendBuyEvidencePanel` 的 `open` 默认 `ref(false)`，首屏各占**一行折叠条**，不是展开的大块。
- 本轮 §3.1 已删掉两个面板展开态的重复 `<h3>`，展开态又少两行。

**剩余"收进一张卡"本轮不做**：两个面板交互完全不同（清仓 vs 重算/撤销），合并成一张卡要重写组件契约，收益（省一行）低于风险（动交互面）。按"不要导致新问题"的约束，保持现状。若将来用户仍觉拥挤，再单独评审卡片化。

### 3.4 批次下拉禁用 → 无选项不渲染

`ReconQueueFilter.vue:24-38`：当 `batchOptions.length === 0` 时整个 `<el-select>` 用 `v-if` 不渲染，而不是 `disabled` 摆一个永远点不动的"来自全部导入"占位。判据：**没有可选项的控件不存在，不禁用**。

### 3.5 卡片文案重复 → 三层归位（用户本轮重点）

按 §2.1 分层，落到卡片：

1. **卡片层**（`ReconQueueCard.vue:39`）：通用指引不渲染，特有原因保留。卡片从四行降到三行。
2. **正文层**：`reconLabels.ts:20` 的 no_anchor 文案"没有可对照的流水，核对不了"——没说哪里对不上、差多少——改成带数字的诊断，与 facts 合并成一行（如"份额对不上 · 差 50"）。这正是用户说的"融合"。
3. **筛选条层**：让"核对差异"这类 what 说明在 judge 段常驻（`reconTasks.ts:40` 目前只在选中 chip 时经 `ReconTaskBrief.vue:6` 显示）——否则撤掉卡片指引后"怎么核"没人说。
4. **抽屉层**：stateReason 完整保留，不动。

---

## 4. 验证计划（评审通过后执行）

1. **回退探针**：改文案/渲染前，先确认新用例在 base 版本必败（尤其 `stateReasonScope` 二分、批次下拉 `v-if`）。
2. **变异验证**：把判据变异回旧行为，确认对应用例转红（防假绿）。
3. **几何/实机**：用系统 Edge（`C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe`）截图对比首屏，确认横幅块数下降、待办队列上移。
4. **CI**：eslint + prettier + stylelint + vue_size 守卫（裸 `font-size` 禁止）+ 前端 e2e。注意 Vue 包容子组件报错，e2e 断言须含 pageerror。
5. **门禁**：三守卫只减不增；改路由才跑 `check_api_conventions.py --write`（本轮若走 A 加 API 则需跑）。

---

## 5. 不做什么（避免过修）

- 不碰后端 `cleared_anchor_exempts_flow_check`（D182 已收口，无新状况）。
- 不引入状态机（抽屉开合是布尔，无转移）。
- 不改抽屉里 stateReason 的完整叙述。
- 不动 `BondConversionPanel` 等其他有数据才渲染的面板。
- 不动磁盘文件（§0 仅记录阻塞，清理需用户确认）。

---

## 6. 才允许改这条决策的新状况

本文判据写死后，只有出现下列情况才重新评审、才改：

1. **抽屉链路换架构**：`PositionTransactionsDrawer` 不再支持按 `position_id` 挂载，或项目统一改用新的流水组件。
2. **批次来源变了**：`batchId` 从别的入口注入，批次下拉不再为空——那时 §3.4 的"不渲染"判据失效，需重评。
3. **出现第 6 类文案层级**：比如新增"移动端卡片"或"批量处理卡"，现有三层分层不够用。
4. **用户新定调**：明确说某处重复是故意的、要保留。

除以上四种，不再因"看起来还能再优化"而改动。

---

## 7. 拍板结果与落地记录（2026-12-21）

1. **§3.2 路径**：推荐 A 被实测推翻（复用要新建详情 API + 碰冻结文件），改走"复用 `ReconInvestmentTrail`"的就地抽屉——见 §3.2 落地记录。用户拍板"按推荐落地"，此路径为最终形态。
2. **`stateReasonScope` 取值**：`'drawer' | 'both'`（无 `'list'`——卡片层需要"特有原因"留在 `'both'`，`'list'` 语义用不上，去掉避免死枚举）。默认 `'both'`，仅三处通用指引改 `'drawer'`。
3. **§3.3 首屏**：`ReconActionHero` 与两面板本就折叠/单行，无需再压；"收进一张卡"不落地（收益低于风险，见 §3.3）。
4. **§0 磁盘**：用户授权删 21 个已合并 worktree 后解除。

落地：worktree `D:/codes/fm-recon-ux`，分支 `fix/recon-ux-density`，基于 dev `12e1003cc`。验证：vue-tsc 通过、对账 25 文件 304 单测全绿（新增 scope 回退探针 + 抽屉接线断言，均做过变异验证）、vue_size / view_thickness / css_vars / design_doc_index 四守卫全绿、eslint / prettier / stylelint 通过。
