# 对账中心整体复盘与问题登记（2026-12-22）

- 日期：2026-12-22
- 状态：**复盘记录 + issue 已登记**；3 处小修已在本地工作区，待走 `fix/...` PR 合入 `dev`。
- 来源：owner 实测反馈与截图（待办队列：能一键处理 0 / 要你判断 54 / 已处理 432；chips：核对差异 20 / 补记缺漏 30 / 修正数据 4；银华瑞和混合C #025476 出现两张相同卡）。
- 关联文档：[reconcile-workbench-unify-plan-2026-12-21.md](./reconcile-workbench-unify-plan-2026-12-21.md)、[recon-workbench-ux-density-design-2026-12-21.md](./recon-workbench-ux-density-design-2026-12-21.md)
- 关联 issue：#3956（抽屉归属账本误报）、#3957（重算口径不一致）、#3958（重复卡/缺账户账本）、#3959（分段文案）、#3960（投顾无买入流水批量处置）、#3961（补买入流水缺新增入口）、#3962（记为已清仓改名与引导）、#3963（首屏静默刷新）

---

## 0. 一句话结论

对账中心不是「只有几个 bug」，而是**长期叠补丁后的多域拼接体**：既有真实 bug，也有一个持续制造 bug 的结构性原因——七个后端域各自扫描，前端用纯函数把原始快照硬拼成一条队列；任务契约、字段口径、可执行动作分散在各处，每加一个域就要在队列构建、抽屉、动作、文案、测试多处补分支。用户感觉「改了好几轮仍不对」不是错觉。

本轮共定位 8 项问题（其中 1 项已在工作区修复，另 2 处相关小修也已改），全部登记 issue；另有 2 处小修（胶囊按钮、首屏加载态漏域）写入 §3，建议按 §4 的顺序推进。

---

## 1. 用户反馈逐条对照

| 用户反馈 | 结论 | 处理 |
|---|---|---|
| 「重新检查持仓差异」不是胶囊 | 确认漏改。上一轮 `reconcile-workbench-unify-plan-2026-12-21.md` §2.2 第 3 条写了「本轮不动 PageHeaderBar」，导致页头唯一主 CTA 仍是 6px 圆角 | 已在 `WorkbenchHead.vue` 局部加 `border-radius: var(--radius-pill)`（§3） |
| 整体是有 bug 还是一直打补丁 | **两者都有**：架构债（7 域硬拼、口径分家、契约缺字段）+ 真实 bug（归属账本误报、重算空转、重复卡不可区分） | 评估见 §2，问题拆到 #3956~#3963 |
| 分段名「能一键处理 / 要你判断」太 AI 化 | 确认。文案在 `constants/reconTasks.ts`，Hero 还有多句同源文案 | #3959，建议改为「待确认 / 待核对 / 已处理」，同步 `ReconActionHero` |
| #025476 出现两张相同的分红证据卡，是否记错 | 队列按 `position_id` 出条，同产品多持仓就会两张卡；卡片缺账户/账本无法区分。是否同账本重复 Position 行还需用 SQL 核实 | #3958（含只读 SQL）；归属账本误报另见 #3956 |
| 点「补买入流水」抽屉显示未归账本、提示归置但无入口，而轨迹显示「天天基金」 | 用户判断正确：记录本就归在天天基金，不需要归置。`ReconContextPanel` 的 `target` 漏了 `dividend`/`share` 分支，默认落到未归账本；轨迹用同一个 `ledger_id` 查对了 | **已修**（§3），登记 #3956 |
| 投顾买入的分红没有买入流水，逐个手补压力大，怎么办 | 投顾买入通常没有单笔买入流水，现有扫描一律按 `no_buy_flow` 出 judge 待办，且 dividend 项没有忽略入口 | #3960（待决策：推荐先 A 来源豁免 + B 批量归档/可恢复，C 导入侧虚拟买入后置） |
| 丰山转债提示重算分红，点了却说「没有需要清除的自动分红流水」 | 扫描口径（含 `dividend_tax/reinvest/split`）与清理口径（仅自动现金分红）不一致；preview `total=0` 时前端直接 return，不写库不刷新，待办永久滞留 | #3957（收紧分诊：仅 `_auto_cash_dividends` 非空才给重算） |
| 「记为已清仓」敢不敢点、数据去哪、按钮名奇怪 | **可以放心点**：后端不删任何交易，建 0 份额 cleared 持仓并把流水挂回，写 AdjustmentLog 可撤销；问题是名称易误解、结果关闭后无持久查看/撤销入口 | #3962（改名 + 去向引导 + 持久撤销/已处理段入口） |
| 进页面像每轮重算、要等好几秒 | 并非每次全量重算：只有 freshness `stale` 时才同步跑域 B。但 `loadAll` 先串行等 freshness 再并行拉 9 个接口，无缓存，loading 时整块替换列表，体感就是重算 | #3963（先展示快照 + 后台静默刷新；本轮顺带修了 `isLoading` 漏两域） |

---

## 2. 整体评估：为什么几轮之后仍与预期不一致

### 2.1 现状结构

- 七个后端域（A~G）+ 实时扫描（份额、分红证据）各自返回原始行；`index.vue` 把它们装进 `queueSource`（`frontend/src/views/asset/investment/reconcile-workbench/index.vue@dev:250-264`）。
- `utils/reconQueue.ts` 用按 `kind` 分发的联合类型，把每类原始行翻译成 `ReconQueueItem`；卡片、抽屉、动作面板再各自按 `kind` 走分支（`ReconContextPanel.vue`、`reconDrawer.ts`、`ReconItemAction.vue`）。
- 每个域有独立 loader 与独立 loading 标志（`useWorkbenchDomains.ts`），首屏 `loadAll` 串行 await freshness 后 `Promise.all` 拉 9 个接口。

### 2.2 三个结构性缺口

1. **字段契约不统一，靠各组件记得补分支**
   - 例：`DividendEvidenceItem` 已有 `ledger_id` / `account_name`，但队列卡片（`reconQueue.ts`）不拼账户/账本；抽屉的 `ReconContextPanel` 忘记加 `dividend`/`share` 分支就误报未归账本（#3956、#3958）。
   - 轨迹用 `reconTrailQuery` 读了同一个 `ledger_id`，所以「上面说未归账本、下面显示天天基金」自相矛盾。
2. **扫描口径与可执行动作口径分家**
   - 扫描在 `dividend_evidence_audit.scan_dividend_evidence_gaps`，重算另走 `_auto_cash_dividends` + preview；分诊只看 `reason == dividend_before_buy`，不看是否真有可清行 → 按钮存在但必空转（#3957）。
   - 动作文案与抽屉能力也分家：按钮写「补买入流水」，抽屉在有流水时只有编辑/删除（#3961）。
3. **首屏状态只有「loading / 非 loading」**
   - 没有缓存与 SWR，任何 loader 未回都用 `ReconStatusState` 的整块 spinner 盖住列表；用户无法区分「首次加载」「后台刷新」（#3963）。
   - `isLoading` 还曾漏掉 `shareLoading` / `dividendEvidenceLoading`，会让自动落档在数据回来前误判。

### 2.3 结论与后续方向

- 这轮的具体缺陷按 §4 先修；**结构收敛**建议作为后续方向（本轮不另开空泛架构卡）：把「每个域的原始行 → 队列项」的翻译统一收口为一层带契约测试的投影（后端统一输出或前端单一 adapter 映射），抽屉/动作只读投影字段，不再各处按 kind 补分支；新域上线前先补契约测试与可执行的失败态。

---

## 3. 本次已修（本地工作区，未提交）

| 位置 | 改动 | 对应问题 |
|---|---|---|
| `frontend/src/views/asset/investment/reconcile-workbench/components/WorkbenchHead.vue` | 页头主按钮加 `class="workbench-head__run"` 与局部 style `border-radius: var(--radius-pill)`（不动全局 el-button） | 胶囊按钮漏改 |
| `frontend/src/views/asset/investment/reconcile-workbench/components/ReconContextPanel.vue` | `target` computed 补 `dividend` / `share` 分支：`ledgerId: row.ledger_id ?? null`，与轨迹同源 | #3956 |
| `frontend/src/views/asset/investment/reconcile-workbench/index.vue` | `isLoading` 补 `domains.shareLoading.value || domains.dividendEvidenceLoading.value`，防止数据未回时提前落档 | #3963 相关 |

验证（2026-12-22）：
- `npx vitest run src/views/asset/investment/reconcile-workbench/utils/__tests__/dividendQueueItem.spec.ts src/views/asset/investment/reconcile-workbench/utils/__tests__/reconDrawer.spec.ts`：2 文件 21 条通过；
- 三个改动文件 `npx eslint --max-warnings 0` 通过；`WorkbenchHead.vue` stylelint 通过；
- `node ../scripts/check_vue_size.mjs` 扫描 710 个 vue 文件（阈值 400 行）无超限。

注意：当前分支为 `dev`，以上改动尚未提交；按 AGENTS.md 禁止直接提交/推送 `dev`，需切 `fix/...` 分支提交并开 PR 合回 `dev`（#3956 可在 PR 正文写 `Closes #3956`）。

---

## 4. 建议落地顺序与待拍板项

### 立即（小改、可马上提 PR）

1. **#3956**：工作区已修，切 `fix/recon-context-ledger` 之类分支提 PR；同时可把 `isLoading` 漏域与胶囊按钮一并带上（三项同属对账工作台小修）。
2. **#3959**：分段文案改为「待确认 / 待核对 / 已处理」（待 owner 确认最终词），同步 `ReconActionHero` 与相关单测。
3. **#3957**：收紧扫描分诊——只有 `_auto_cash_dividends` 非空才给 `recomputable` / 重算按钮，否则给人工核对原因；加反向单测。
4. **#3958**：先在库里跑只读 SQL 核实 #025476 是否同账本重复 Position；然后卡片补账户/账本（用已有 `account_name` / `ledger_id`）并纳入搜索。

### 需要 owner 拍板

5. **#3960 投顾方案**：建议先 A（账户/账本来源标记，扫描豁免投顾持仓的 `no_buy_flow`）+ B（按账户/来源批量忽略/归档且可恢复）；C（导入侧虚拟买入）后置，避免短期污染 XIRR/成本。需要 owner 确认来源标记挂在账本还是账户、以及是否接受「投顾持仓不产生补买入待办」的口径。
6. **#3962 记为已清仓**：确认新按钮名（建议「归入已清仓持仓（保留流水）」或「补建已清仓持仓」）；结果页加「去该账本查看」+ 关闭弹窗后仍可撤销的入口。
7. **#3963 首屏缓存**：确认前端快照缓存的存储位置与失效策略（按 family + 数据时间戳），以及是否需要后续后端异步 run。

### 可排后

8. **#3961 补买入流水入口**：与 #3960 一并考虑；若保留手工补流水路径，抽屉必须有新增流水入口（带当前账本/代码），否则改按钮文案。
9. **结构收敛**：把队列投影收成单一契约，减少「新增域漏分支」；本轮仅记录方向，不挂具体卡。

---

## 5. Issue 登记清单

| Issue | 标题 | 里程碑 | 标签 | 状态 |
|---|---|---|---|---|
| #3956 | [bug] 对账抽屉「来龙去脉」把分红证据/份额核对项误报为未归账本 | #17 账本能力对齐 | bug, 前端 | 本地已修，待 PR |
| #3957 | [bug] 分红证据「重算分红」扫描与清理口径不一致，丰山转债类待办空转滞留 | #17 账本能力对齐 | bug, 后端, 前端 | 待修 |
| #3958 | [bug] 分红证据/份额核对卡缺账户账本标识，同产品多持仓出现重复卡（#025476） | #17 账本能力对齐 | bug, 前端 | 待核实 SQL + 修复 |
| #3959 | [feat] 对账工作台分段文案去 AI 化：「能一键处理 / 要你判断」待改名 | #17 账本能力对齐 | enhancement, 前端, 产品 | 待 owner 确认文案 |
| #3960 | [feat] 投顾买入无买入流水的分红证据批量处置（来源豁免 + 批量归档，待决策） | #2 基础数据 | enhancement, 需决策, 产品, 后端, 前端 | 待 owner 拍板 |
| #3961 | [bug] 分红证据「补买入流水」抽屉没有新增流水入口 | #17 账本能力对齐 | bug, 前端 | 待修（关联 #3960） |
| #3962 | [feat] 域 F「记为已清仓」改名并补去向引导与持久撤销入口 | #17 账本能力对齐 | enhancement, 产品, 前端 | 待拍板文案 + 实现 |
| #3963 | [feat] 对账中心首屏先展示已有快照、后台静默刷新 | #17 账本能力对齐 | enhancement, 前端 | 待实现（isLoading 漏域已修） |

> 说明：#3960 已与 #3961 互相评论关联；#3958 正文引用 #3956。既有相关卡：#1205（投顾组合调仓/双层记账）、#3647（投顾组合行导入）、#3605 / #3932（已关闭）。
