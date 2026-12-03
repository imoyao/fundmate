# 交易流水 · 桌面端重设计

**状态**：设计定稿 v1.4（2026-11-01 落实施，见 §十三）· 汇总卡片化 + 内部标记人话化 + 详情面板重做 + 行展开手风琴
**原型**：`docs/design/transaction-flow-redesign-prototype.html`（可交互，单文件离线可开）
**范围**：`/asset/transactionList` 桌面端（表格视图 + 流水线视图）· 边界见文末「不做」

> **v1.1 与 v1.0 的差异（实测推翻了初稿的两处判断，实施时以本文为准）**
> 1. §三「已清仓」的判据**从 `position_id === null` 改为后端下发的 `position_state`**：
>    #2343 起清仓不再删行（`ownership_status='cleared'`），已清仓的流水 `position_id` 仍有值，
>    按 null 判会让胶囊几乎永不出现。
> 2. §十二-2 的行高：实测 `tr` 的 `height` 是**最小高度**语义，两行产品单元 + 胶囊会自然撑高，
>    无需把全局 44px 基线改成 48px（改了反而影响账本 Tab 与持仓抽屉）。

---

## 一、谁的什么问题

现在这页能看能筛，但有四处让「对账」这件事变慢：

| # | 现象 | 代码证据 | 为什么是问题 |
|---|---|---|---|
| 1 | 已清仓的流水打「已删除」，且整格 `opacity .5 + grayscale` | `components/TransactionTable/index.vue:126` 输出「已删除」，`:316` 定义整格置灰 | 「已删除」是数据库视角，用户做的是「清仓」。一条真实发生过的买入被涂成失效数据，金额与日期一起看不清 |
| 2 | 账户级流水（存入 / 取出）也被打「已删除」 | 同一判据 `position_id === null` 覆盖了 `deposit` / `withdraw`——它们本来就没有持仓行 | 假阳性。用户看到「账户现金 · 存入 ¥68.76 · 已删除」会以为钱没了 |
| 3 | 表格没有账户列；流水线里只是「账户：xxx」纯文本，不可点 | `TransactionTable/index.vue:210` 有 `showAccount` 开关但流水页没传；`TransactionTimelineView.vue:146` 是纯文本 | 「这笔钱在哪个账户」是核对流水时最常问的第二句话。知道而不给跳转，等于让用户自己去账户页翻 |
| 4 | 流水线按**日**折叠，默认展开近 30 天 | `transactionListModel.ts:72 groupByDate` / `:112 isDateInLast30Days` | 桌面上一天通常只有一两笔，按日分组就是一屏空折叠头；节奏感被切碎 |

外加一处既有缺陷：类型色用 `--color-rise` / `--color-fall` 直接作文字，白底对比度 **3.86:1 / 2.0:1**，正文档不达 AA。

---

## 二、设计计划

### 颜色 · 五个角色

| 角色 | 值 | 用途 |
|---|---|---|
| 纸 | `#fdfbf7` / `#f5f0eb` | 页面底 / hover 底（暖奶油档，沿用 `design.md`） |
| 进 | `--color-rise-ink` `#c0341f` | 买入、存入（加仓方向） |
| 出 | `--color-fall-ink` `#1f6b43` | 卖出、取出（减仓方向） |
| 墨 | `#2d2a24` / `#716a60` | 数字与一切非方向信息 |
| 边 | `--border-light` | 行分隔（取代斑马纹） |

**颜色只回答一个问题：这笔钱往哪个方向走。** 状态、账户、备注一律退回墨色层级——这是本设计最硬的一条自律，也是它不像「通用后台」的地方。

### 字体 · 两个字族

- **Inter / MiSans**：中文与标签，13–14px，行高 1.6。
- **SF Mono / JetBrains Mono**：只给数字——金额、价格、份额、日期、笔数。全部 `tabular-nums`，小数点纵向对齐。

字阶只用三档：页标题 30/300、行内主信息 14/500、元信息 12/400。**没有第四档。**

### 版式 · 三条横带

页头（我是谁）→ 汇总条（这段时间发生了什么）→ 筛选 + 列表（具体哪一笔）。列表卡内再分两层：卡头（视图 + 计数）+ 内容。

```
┌─ 页头（一层页头 · 操作槽在右）
│   交易流水                                         [导出 CSV]
│   买入、卖出、转入转出的完整记录，按交易日倒序排列
├─ 汇总条（跟随筛选，一行读完就够）
│   近一年 · 买入 ¥86,320.44 24笔 · 卖出 ¥42,100.00 11笔
│          · 分红 ¥312.50 3笔 · 手续费 ¥28.45 · 净投入 +¥44,220.44
├─ 筛选（一级 = 分段控制器，二级 = 三个下拉）
│   [全部][买入][卖出][分红][存入][取出]   资产▾  状态▾  时间▾   ↻
├─ 列表卡
│   卡头：[表格|流水线]        共 N 条 · 按交易日倒序 · 金额不含手续费
│   表头：资产(冻结) │ 账户 │ 日期 │ 类型 │ 价格 │ 数量 │ 金额 │ 手续费 │ 状态 │ 备注 │
│   行：  名称 [已清仓] │ 招商证券› │ 2026-10-13 │ 买入 │ 2.9223 │ 3,421.96 │ …
│          # 021180      ↑ 可点跳账户                ↑ 涨红(ink)      ↑ tabular-nums
└─ 流水线视图：月分组（sticky 月头 + 月内合计）
    日期 │ 类型 │ 资产 + 备注 │ 账户 │ 金额(±) │ 状态
```

**列宽预算**：表格 11 列的目标宽度合计 **1086px**（各列下限），表格 `width: 100%` 随容器拉伸；1366 屏可视 1098 → **不横滚**。流水线用 7 列固定栅格，账户独立成列——同一账户的流水上下对齐，扫一眼就是「这个账户最近在干什么」。

> **实测（2026-11-01，Chromium 打开 `file://` 原型）**：表格渲染宽度 1440 视口 **1106px**、1366 与 1280 视口 **1088px**；三个视口下 `documentElement.scrollWidth === clientWidth`，**均无横向滚动**。即「1086」是列宽预算不是渲染宽度——实施时判据用「无横向滚动」，不要拿 1086 当死值。

### 原则 · 三条自守

1. **一屏只有一个视觉焦点：列表本身。** 汇总条压到一行，不用 5 张大数字卡。
2. **状态默认不出声。**「成功」是常态，常态不染色。
3. **已清仓不是「坏数据」。** 不打灰、不删除，只加一枚安静的胶囊。

---

## 三、语义规则（本设计的核心）

每条都是「判据 → 渲染 → 为什么」。这几条一旦写错，页面不报错、只是慢慢说谎。

| 规则 | 判据 | 渲染 | 为什么 |
|---|---|---|---|
| 持仓状态三态 | **后端下发 `position_state`**（`held` / `cleared` / `account`），判据实现在 `services/txn_name_resolver.resolve_transaction_position_states` | 见下三行 | 判据要看 `ownership_status` 与「持仓行是否还在」两件事，前端只有 `position_id`，猜不出来；而且这套口径已经变过一次（#2343 清仓不删行），前端抄的那份必然滞后 |
| 已清仓 | `position_state === 'cleared'` | 名称右侧一枚**已清仓**胶囊（`--bg-soft` 底 / `--text-tertiary-ink` 字），**不打灰**；`title`：「持仓已清仓或被合并，流水与金额保留」 | 用户做的是清仓，不是删除。整格置灰把真实流水说得像失效数据，顺带毁掉可读性 |
| 账户级流水 | `position_state === 'account'`（后端按 `type ∈ {deposit, withdraw}` 判） | **不打任何标记**；名称旁一枚「资金流水」弱化字 | 存入 / 取出本来就没有持仓行，标「已删除」是纯假阳性 |
| 内部代码 | `symbol` 以 `_` 开头（`__CASH__` 等） | **整段不渲染代码位**（而不是印 `# --`）；无障碍名由资产名承担 | 内部标识泄漏到界面，既不可读也不可核对 |
| 账户 | `ledger_id` 有值 / 无值 | 统一为可点胶囊 **账户名 ›** → `/asset/ledgers/:id`；无 `ledger_id` 时是虚线「未归属账户」，**不伪装成链接**（无箭头、`title` 说明不可跳转） | 可点与否必须能从外观分辨，否则用户点了没反应 |
| 状态 | `status` | 成功 / 未知＝12px 灰字、不出声；只有**失败**（危险色）、**可撤单**（沙金）着色；**已撤单**加描边胶囊 | 满屏绿色「成功」标签会把注意力从金额上拽走 |
| 类型着色 | `type` | 一律 `-ink` 令牌 | 现值 3.86:1 / 2.0:1 不达 AA，顺手一并修 |
| 金额口径 | 视图 | 表格＝成交额（**无符号**）；流水线＝资金流向（**±，不染色**），标注「＋入账 / −出账」 | 流水金额不表示涨跌，染红绿是错误语义（共享组件自己在注释里也是这么写的，流水线那处属漏网） |
| 斑马纹 | — | 去掉，改 `--border-light` 行分隔 + hover `--bg-soft` | 条纹底是冷灰 `--bg-muted`，与暖色体系并置发脏；行内已有两条信息线，条纹只增噪点 |

**关于红与绿**：这里不是「涨跌」，是「敞口增减」——红＝增加敞口（买入 / 存入），绿＝减少敞口（卖出 / 取出）。之所以仍用红绿，是因为 A 股用户的肌肉记忆就是「红增绿减」；但两个色值都取 `-ink` 档且**只允许出现在类型列与方向列**，金额列一律墨色。一旦让金额也染红染绿，读者就会把「卖出得了一笔钱」读成「亏了」。

---

## 四、汇总条口径（**数字必须有公式**）

汇总条是这次唯一新增的「聚合数字」。仓库里已经有过「已实现盈亏两套口径并存、互相矛盾」的先例，所以这里先把公式钉死，再由后端按同一公式返回——前端不做二次求和。

| 指标 | 公式 | 单位 / 说明 |
|---|---|---|
| 买入 | `Σ amount WHERE type = 'buy' AND 非转换腿` | 成交额（**不含手续费**），带笔数。转换转入不是新申购，剔除 |
| 卖出 | `Σ amount WHERE type = 'sell' AND 非转换腿` | 同上。转换转出不是赎回，剔除 |
| 转换 | `Σ 转入腿 amount − Σ 转出腿 amount` | 净额（正=净投入），`count` 是**组数**不是腿数。设计见 `fund-conversion-design-2026-10-17.md` §3.4 |
| 分红 | `Σ amount WHERE type ∈ {dividend, dividend_cash} AND 非转换腿` | 同上。**两个码必须合计**：历史导入写 `dividend`、新链路写 `dividend_cash`，真机库里并存（实测 69 + 33 笔） |
| 手续费 | `Σ fee`（全类型） | 单独一行，不进任何金额 |
| **净投入** | `买入 + 转换 + 手续费 − 卖出 − 分红` | 「为了这套持仓，我净从口袋里放进去多少钱」。正数＝净投入，负数＝净取出，符号必须显示 |

**为什么不把手续费摊进买入**：摊进去以后「买入金额」就不再等于成交额，与表格的金额列对不上；用户拿汇总条去核表格会差一笔，而差在哪儿看不出来。手续费单独一行，四个数各自可核。

⚠️ **原型里的数字是示意，不等于本公式**：原型页汇总条显示「净投入 +¥23,381.14」，恰为 `50,541.76 − 27,160.62`，未计手续费与分红。实施时以本节公式为准，**不要照抄原型的数值**。

> **实施（v1.2）**：`GET /api/transactions/summary/` → `services.build_transaction_summary`。
> 一次 `GROUP BY txn_type` 取齐四个数，**分做整数运算**、只在出口换算元（浮点累加在几百行上
> 就会出现 0.01 漂移，而这是印在屏幕上的钱）。筛选与列表**共用**同一套 WHERE；前端零求和。
> 两条判据钉在测试里：公式（56）与「25 笔不分页」。存款/取款不计入净投入（资金搬运不是
> 为持仓投进去的钱），但它们的**手续费计入**——这一差异由 `test_fee_covers_all_types_but_net_only_uses_four` 守。
>
> **分红两码（真机数据核对时发现，v1.2 修正）**：公式初稿写 `type='dividend'`，拿开发库
> 1512 笔实测才发现 `dividend_cash` 另有 33 笔 ¥1,027.84 被漏掉——页面上不会报错，只是
> 「分红」少一截、「净投入」多一截，而且列表与汇总少的是同一批，看起来完全自洽。
> 现将两码收进 `core.constants.DIVIDEND_TXN_TYPES`（与 analytics `_DIVIDEND_TYPES` 同口径），
> 汇总桶与 `type=dividend` 筛选**都**按集合认；真实数据核对结果：
> 买入 806 笔 ¥2,690,115.27 / 卖出 533 笔 ¥1,946,198.43 / 分红 102 笔 ¥3,487.21 /
> 手续费 ¥517.41 / 净投入 **¥740,947.04**（与独立 SQL 逐项一致）。

---

## 五、月分组

| 项 | 规则 |
|---|---|
| 粒度 | 按**月**，不按日。桌面上一日一两笔，按日分组全是空折叠头 |
| 月头 | sticky，带月内合计：笔数 / 买入 / 卖出 / 净额 |
| 默认展开 | 最近**两个月**（原为近 30 天） |
| 心智对齐 | 与手机端「交易记录」的分节一致——分节回答的是「这段时间的节奏」，与屏宽无关 |

---

## 六、逐项对照：旧 → 新

| 位置 | 旧 | 新 |
|---|---|---|
| 孤儿流水标记 | 「已删除」灰字 + 整格置灰 | 已清仓胶囊，不打灰，带 `title` 说明 |
| 账户级流水 | 也打「已删除」 | `deposit` / `withdraw` 不打标，代码位显示「资金流水」 |
| 内部代码 | 显示 `# _CASH_` | 下划线开头的内部码不显示 |
| 账户 | 表格无此列；流水线纯文本 | 两条视图都独立成列，可点胶囊跳账户 |
| 状态 | 每行一枚绿色 `el-tag`「成功」 | 成功静默；仅异常态着色 |
| 类型着色 | `--color-rise` / `--color-fall` 作文字 | `-ink` 令牌（对比度达标） |
| 斑马纹 | `stripe` | 行分隔线 + hover |
| 筛选 | 4 个下拉平铺 + 刷新 | 一级＝类型分段控制器（6 项），二级＝资产/状态/时间 + 重置 |
| 时间分组 | 按日折叠，默认近 30 天 | 按月 + sticky 月头 + 月内合计，默认近两月 |
| 金额口径 | 表格无符号；流水线带正负且**自动染色** | 表格无符号；流水线 ± 不染色 |
| 页面头部 | h2 + 副标题 + 一张筛选卡（页头下又起工具条） | 一层页头（`PageHeaderBar` + `#action`），筛选与列表同处一张卡 |
| 汇总 | 无 | 一行汇总条，跟随筛选 |

---

## 七、文案（界面口吻，不道歉、不模糊）

| 场景 | 文案 |
|---|---|
| 空状态标题 | 没有符合条件的流水 |
| 空状态正文 | 当前筛选下没有任何记录。放宽时间范围，或清空筛选重新看。 |
| 空状态动作 | 清空筛选 |
| 已清仓 `title` | 持仓已清仓或被合并，流水与金额保留 |
| 未归属账户 | 未归属账户（虚线，不可点） |
| 卡头副行 | 共 N 条 · 按交易日倒序 · 金额不含手续费 |
| 流水线金额列头 | 金额（＋入账 / −出账） |

按钮说什么，回执就说什么——「清空筛选」按下后列表立刻为空，不弹 toast。

---

## 八、无障碍与响应式基线

- **对比度**：方向色一律 `-ink` 令牌；本设计引入的胶囊用 `--text-tertiary-ink` on `--bg-soft`，不靠透明度区分状态。
- **键盘**：账户胶囊、编辑按钮、分段控制器全部可 Tab 可达且 `:focus-visible` 有可见环；行本身不可点（避免「点了没反应」）。
- **动效**：只保留响应用户动作的（浮层、hover 200ms）；`prefers-reduced-motion: reduce` 下过渡压到 0.01ms；无编排式入场。
- **语义**：状态不只靠颜色（文字 + 描边/字重）；已清仓用胶囊（文字）而非灰度。
- **不做 emoji 当图标**；图标一律 EP 图标或内联 SVG，`aria-hidden` 并配文字名。

---

## 九、改动映射

| 文件 | 改什么 | 验收 / 风险 |
|---|---|---|
| `components/TransactionTable/model.ts` | 新增 `positionStateOf(row)` → `held \| cleared \| account`、`assetMetaOf(row)`（内部码不显示 / 账户级显示「资金流水」）、`statusTone(row)`；`typeClass`（现有 `:68`）改用 `-ink` 令牌 | 纯函数，单测直测。这里是「已清仓」文案的**唯一来源**，账本 Tab / 持仓抽屉共用 |
| `components/TransactionTable/index.vue` | 「已删除」→ 已清仓胶囊 + `title`（`:126`）；删掉整格置灰（`:316`）；账户列胶囊化（`showAccount` 已存在，补无 `ledger_id` 虚线态）；状态列静默化；单元格 48px | 账本 Tab / 持仓抽屉共用此组件，文案与配色会一起变（**预期内**）。48px 行高需在 `design.md`「行高例外」登记 |
| `views/asset/transactionList/transactionListModel.ts` | 新增 `groupByMonth` / `monthSummaryOf`；`signedAmount`（`:150`）保留；`groupByDate`（`:72`）/ `dayBalanceOf`（`:85`）/ `isDateInLast30Days`（`:112`）随视图下线 | 现有单测里日分组相关 6 条要改写成月分组，断言值按真实数据核 |
| `TransactionToolbar.vue` | 类型从 `el-select` 换 `SegmentedControl`；资产/状态/时间并一行；symbol 改可清除胶囊 | `guard_segmented.py` 必须绿（走 `SegmentedControl`，不写 `el-segmented`） |
| `TransactionTableView.vue` | 传 `show-account`；列序与列宽按本文档；去 stripe（`el-table` 的 `stripe` 现有 `:102`） | 判据是**无横向滚动**（1366 视口 `scrollWidth === clientWidth`），不是「合计 ≤ 1086」——1086 只是列宽下限预算 |
| `TransactionTimelineView.vue` | 日折叠 → 月分组 + sticky 月头 + 月内合计；7 列栅格；账户列；金额不染色 | `el-collapse` 的 sticky 头在 `el-scrollbar` 内**需实测**；触底加载逻辑不变 |
| `views/asset/TransactionList.vue` | 页头换 `PageHeaderBar` + `#action`（导出）；插入汇总条；传参给两个视图 | keepAlive 与 `?symbol=` 预筛逻辑保持原样，不动 |
| 后端 `GET /api/transactions/summary` | 与列表同筛选参数，返回买入/卖出/分红的笔数与金额、手续费合计、净投入（分转元） | **已实现（v1.2）**，路径 `/api/transactions/summary/`。要点：与列表**共用** `filters_from_args` + `_filtered_transaction_query`，独立 `GROUP BY` 聚合（不拿分页数据求和），分做整数运算。整块未就绪时前端不渲染（不留空容器），**不用当页数据凑数** |
| `TransactionSummaryBar.vue`（v1.2 新增，v1.4 改卡片式） | 每指标一张卡：范围 · 买入 · 卖出 · 分红 · 手续费 · 净投入（带符号） | 纯展示组件，**零求和**；`v-if="summary"`（未取到不渲染）；净投入 `title` 写明公式 |
| **新增** `components/TransactionTable/TransactionAssetCell.vue` | 资产单元格：名称 + 代码位 + 已清仓胶囊 / 资金流水弱化字 | 三态各一条渲染路径，**没有一条会把整行置灰** |
| **新增** `components/TransactionTable/TransactionAccountCell.vue` | 账户单元格：可点胶囊（带 `›`）/ 未归属虚线（无箭头 + `title`） | 判据只看 `ledger_id` 有没有值 |
| **新增** `components/TransactionTable/TransactionDetailPanel.vue` | 展开详情：确认日 / 来源 / 备注全文 / 费用明细 / 持仓现状 / 溯源 / 编辑入口 | 只渲染不取数；三态（loading / error+重试 / data）分开，不合并成一个 `null` |
| **新增** `views/asset/transactionList/TransactionTimelineRow.vue` | 流水线一行（7 列栅格） | 拆出理由：视图管分组折叠，行管「一笔怎么读」；顺带守住 400 行门禁 |
| **新增** 后端 `GET /api/transactions/<int:id>/` | 单条详情：列表行全部字段 + `import_hash` / `updated_at` / `plan_id` / `position`（当前份额、清仓时间） | **按需取**：展开哪行取哪行。列表不发这些字段（避免「一次全拿到」），跨家庭与不存在同返 404 |
| **新增** 后端 `position_state`（列表行字段） | `resolve_transaction_position_states`：按 `ownership_status` + 持仓行是否存在判定 | 这是 §三 三态判据的唯一出处；`tests/domains/test_transactions.py::TestTransactionPositionState` 5 条钉住（含 #2343 清仓不删行场景） |

---

## 十、验收判据

1. 表格视图无「已删除」字样；`position_state === 'cleared'` 的行显示「已清仓」胶囊，且该行 `opacity` 与 `filter` 均为默认值（`grep` 不到整格置灰的样式规则）。
2. `position_state === 'account'` 的行走 `account` 分支：无胶囊、名称旁为「资金流水」弱化字。
3. `symbol` 以 `_` 开头时不渲染代码位；该单元格无障碍名仍含资产名。
4. 两条视图都有账户列；有 `ledger_id` 时是 `a[href]` 指向 `/asset/ledgers/:id`，无 `ledger_id` 时为非链接元素且带「未归属账户」文本。
5. 状态列：`success` 无背景色标签（纯文字）；`failed` / `cancelled` 按规则着色或描边。
6. 流水线视图按月分组，月头 `position: sticky`，月内含笔数/买入/卖出/净额；默认展开最近两个月。
7. 流水线金额显示 ± 且**不含** `--color-rise-ink` / `--color-fall-ink` 作为文字色（涨跌色只属于方向列）。
8. 类型色对比度 ≥ 4.5:1（白底），`audit_text_contrast` 静态复核通过。
9. 无横向滚动：1366px 视口下 `document.documentElement.scrollWidth === clientWidth`；表格列头文字完整不折行（实测基线见 §二「列宽预算」下方的实测注）。
10. 键盘 Tab 序列覆盖：分段控制器 → 三个下拉 → 重置 → 视图切换 → 每行账户胶囊 → 每行编辑；`prefers-reduced-motion: reduce` 下无过渡。
11. 汇总条：后端按 §四 公式返回；**一组已知数据单测**断言 `净投入 === 买入 + 手续费 − 卖出 − 分红`（构造 `买入 100、卖出 40、分红 5、手续费 1` → 净投入 **56**）。前端不得自行求和。
12. **行展开详情按需取**：列表请求体里不含 `import_hash` / `plan_id` / `position`；展开某行才发 `GET /api/transactions/<id>/`，收起不发、已取过不重复发。三条判据由 `transactionDetailOnDemand.spec.ts` 钉住（源码判据 + 变异验证）。
13. **汇总卡片**：每个指标一张独立卡片，hero 数字走 `--text-num-strong`（18px）+ `--font-mono` + `tabular-nums`；卡片栅格 `repeat(auto-fit, minmax(132px, 1fr))`；净投入卡片用主色 accent 拎出。**不得出现裸 px 字号**（stylelint `declaration-property-value-disallowed-list` 会拦）。
14. **内部标记人话化**：`货基持仓迁移为孤儿流水（L3，2026-08-14）` 在表格与流水线两处都渲染为「系统迁移货基持仓时自动生成的记录」+ 徽标（含日期与批次）；**存储层原样不动**，只在展示层转译。普通备注**原样输出**，一条都不能被吞掉或改写。
15. **行展开手风琴**：任何时刻最多一行处于展开态；展开 B 行时 A 行自动收起；展开的行**不得**被同步重入误关（这是真实 bug，见 §十三 v1.4 的实现记录）。
16. **折叠态可翻页**：时间线处于折叠态（内容不满一屏）时，点底部「加载更多」**必须**能加载下一页——此前 `@scroll` 触底依赖容器溢出，折叠态下不溢出 → 事件永不触发 → 加载更多失效。判据：底部是真正的 `<button>`，走 `@click` 而非只靠 `@scroll`。

---

## 十一、不做（明确边界）

- **不做「清仓分析」卡**：那是分析历史持仓的完整周期（对应 #2773 的复盘区块），不是流水列表的一行。
- **不做每行「›」进详情页**：宽屏上会变成一排噪音；桌面直接用 hover「编辑」。
- **不给账户配色点**：账户色会与涨跌色争同一个注意力通道，且 6 种颜色过不了对比度。
- **不动后端列表接口**：本次只新增一个汇总端点，列表契约不变。

---

## 十二、待决 → 已决（2026-11-01 实施拍板）

| # | 问题 | 结论 | 落地 |
|---|---|---|---|
| 1 | 汇总条要不要做？它需要新后端端点 | **拆两步**：v1.1 先落视觉与语义；端点就绪后再接，**整块未就绪时不渲染**（不留空容器，不用当页数据凑数）。**v1.2 已按此接上** | `GET /api/transactions/summary/`（`services.build_transaction_summary`）+ `TransactionSummaryBar.vue`；公式与筛选共用已钉死（见 §四、§十三） |
| 2 | 行高 48px | **不需要改全局基线**：实测 `tr` 的 `height` 是**最小高度**语义，两行产品单元 + 胶囊会自然撑高；改全局 44px 会连带影响账本 Tab 与持仓抽屉 | `src/style/el-table.css` 未动 |
| 3 | 「已清仓」是否够准？`position_id IS NULL` 有两种成因 | **判据整体改为后端下发 `position_state`**——初稿的 null 判据在 #2343「清仓不删行」之后几乎永不命中（已清仓的流水 `position_id` 仍有值）；同时把 `position_id` 非空但持仓行已删的历史数据判成 `cleared`。两种成因的区分（用户清仓 vs 导入合并）仍不做，`title` 里并列说明 | `txn_name_resolver.resolve_transaction_position_states` |
| 4 | 是否需要行展开详情（确认日 / 来源 / 备注全文 / 编辑） | **做，且按需请求**：展开哪行取哪行（`GET /api/transactions/<id>/`），取过即缓存；列表**不预取**详情字段。收起不请求、已取不重复请求都有守卫钉住 | `TransactionDetailPanel.vue` + `TransactionTableView.loadDetail` + `transactionDetailOnDemand.spec.ts`（7 条，含变异验证） |
| 5 | 桌面端是否保留「按日」视图 | **不保留**。按月之后日粒度靠日期列本身即可；再加一层切换只是多一个状态 | `groupByDate` / `dayBalanceOf` / `isDateInLast30Days` / `recentDatesOf` 已随视图下线 |

---

## 十三、实施记录（2026-11-01）

### 已完成

- **表格视图**：已清仓胶囊替换「已删除」、去掉整格置灰、账户列（表格此前根本没有）、状态静默化、去斑马纹、类型色改 `-ink`（对比度从 3.86:1 / 2.0:1 提到 5.60:1 / ~5.7:1）。
- **行展开详情**：确认日 / 来源 / 费用明细 / 备注全文 / 持仓现状 / 导入溯源 / 编辑入口，**按需请求**。
- **流水线视图**：日折叠 → 月分组（sticky 月头 + 月内合计 + 默认展开最近两个**有记录的**月）、7 列栅格、账户列、金额 ± 不染色。
- **筛选**：类型升为一级分段控制器（6 项），资产 / 状态 / 时间留二级下拉；页头换 `PageHeaderBar` + 导出按钮，筛选卡头与列表同处一张卡。
- **后端**：新增单条详情端点；列表行增发 `position_state`；**汇总条端点**（v1.2）——`GET /api/transactions/summary/` 与列表共用同一套 WHERE（筛选参数解析下沉为 `filters_from_args`，两条路径不再各写一份）。

### 汇总条落地（v1.2，2026-11-01）

- **口径**：严格按 §四 公式，后端一次 `GROUP BY txn_type` 聚合，**全程用分做整数运算**，只在出口换算元；前端零求和。
- **为什么不复用列表数据**：列表分页 20 条，对它求和得到的是「这一页的汇总」——看起来像总计、实际只覆盖 20 行。用例 `test_summary_counts_every_row_not_just_one_page`（25 笔 + `per_page=10`）就是钉这个。
- **跟随筛选**：`buildFilterParams` 是列表与汇总**共用**的映射；汇总不跟分页，翻页与触底加载不重取（守卫 `transactionSummaryWiring.spec.ts`）。
- **未取到时不渲染**：`v-if="summary"`，不留空容器；重取时保留旧数字 + 降透明度（`aria-busy`），不闪成空白。
- **范围必须显式**：「全部时间 / 近一年 / 2026-01-01 至 2026-06-30」，且 symbol 预筛要进文案——从产品详情页进来时汇总只覆盖那一个产品，不标出来会被读成全家庭。
- **净投入带符号**：正＝净投入、负＝净取出；两者是相反的事，都印成正数等于说谎。

### 未做（明确边界）

- **「确认日 vs 交易日的差异提醒」**：展开行只如实显示确认日，不判断「是否 T+1」——那需要按产品类型查申赎规则，属另一个功能面。

### 流水线视图微调（v1.3，2026-11-01）

上线后实测反馈的三类问题，一次性收口：

1. **「月份不刷新」是真实 bug，不是感知问题**：原 `watch(transactions)` 在**追加**和**重置**时都无脑 `recentMonthsOf` 重算 `openMonths`。当某月流水很多、用户手动展开它往下滑加载更多时，每次追加都会把展开态重置回「最近两月」，于是正在看的旧月被重新折叠、刚加载的行整组消失——看起来就是「月份没刷新 / 数据没更新」。修复：把决策抽成纯函数 `resolveOpenMonths(prevOpen, groups, isReset)`，仅「首次进入 / 换筛选（首条 id 变或长度变短）」回到默认，**加载更多（追加）保留用户的展开 / 折叠态**。
2. **缺加载动画**：底部只有静态「下滑加载更多数据」，触底时 `loadingMore` 无 spinner，用户以为卡死。改为：`loadingMore` 时显示**旋转环 + 「加载中…」**（`aria-live="polite"`），到底显示「已经到底了」。纯 CSS 旋转环，不引图标字体；`prefers-reduced-motion` 下压到 0.01ms。
3. **拥挤 / 字号不对劲**：把行内字号对齐 §二 字阶——主信息 **14/500**、元信息 **13/400**（原行基准是 `--text-body` 16px，比规格大，所以又挤又「不对劲」）；行 padding `8px → 11px`、栅格列宽微调；月份之间加 `margin-top` + 月体 `padding-bottom`，月头 padding `10px → 12px`，让分组之间有停顿。

> 行为锁定：`transactionListModel.spec.ts` 新增 `resolveOpenMonths` 4 条（首次默认 / 重置回默认 / 追加保留展开 / 追加保留折叠）；`TransactionTimelineView` 的渲染与守卫不变量未变。

### 汇总卡片化 + 人话化 + 手风琴（v1.4，2026-11-01）

v1.3 上线后的实测反馈，本轮一次收口六项：

**1. 汇总条 → 卡片式。** 一行 13px 小字横带里，六个数字全是同一视觉权重，扫时哪个是结论看不出来。改为**每指标一张卡**：hero 数字走 `--text-num-strong`（18px / 600，即 `design.md` 的「指标网格值」档）+ `--font-mono` + `tabular-nums`（右对齐时数字不错位）；净投入是唯一的结论数字，用主色左边框 + `--color-primary-10` 底拎出来。卡片栅格 `repeat(auto-fit, minmax(132px, 1fr))`，窄屏自动折行。

> 字阶一律走令牌：手写 `font-size: 20px` 会被 stylelint 的 `declaration-property-value-disallowed-list` 拦下（#2323），因为 20px 是第 N 种自造档位。

**2. 时间线行布局：grid → flex，消除大片空白。** 原 7 列 `grid` 里资产列是 `minmax(0, 1fr)`，贪吃全部剩余宽度，把账户 / 金额 / 状态整组挤到约 72% 处，账户名前留下一大片没人用的空白。改为 flex：资产列 `flex: 1 1 auto; max-width: 46%`，金额列 `margin-left: auto; width: 108px; text-align: right`——账户名紧贴资产列左侧，金额与状态恒右对齐。

**3. 折叠态「加载更多」失效（真 bug）。** 现象：只有展开的月份能下滑加载，折叠态下拉到底就不动了。根因：触底加载挂在容器的 `@scroll` 上，而容器 `max-height: 75vh`；**折叠态内容不满一屏 → 容器不溢出 → `scroll` 事件永不触发**。修复：底部「加载更多」改成真正的 `<button>`（`@click` → `emit("load-more")`），滚动触底保留（两条路径都能翻页）。加载态保留旋转环 +「加载中…」（`aria-live="polite"`）。

**4. 内部标记人话化。** 备注原文 `货基持仓迁移为孤儿流水（L3，2026-08-14）` 是内部标记，用户读不懂。转译成「系统迁移货基持仓时自动生成的记录」，原标记收进一枚安静徽标（含日期与批次），`title` 里写全「系统迁移产生的占位记录 · 2026-08-14 · 批次 L3」。

> **`L3` 是什么**：来自 `docs/working-notes/money-fund-income-plan-2026-08-09.md` §6.6 的 **L3 数据操作 lane**（备份 → 清空重建 `money_fund_daily_worth` → 4 只货基持仓迁移为孤儿流水）。**与 `docs/spec/cashflow-layers.md` 里的 L3 不是一回事**——后者是资金流水的「收益实现」分层，两者同名不同义，必须区分。
>
> **存储层不动，只在展示层转译**：解析在 `model.ts` 的纯函数 `parseMigrationNote()` 里，返回 `{ isMigration, human, batchDate, batchLevel }`；普通备注原样返回，绝不吞掉用户内容。真实数据核对：开发库 1512 笔里命中迁移正则的 distinct 备注**只有 1 条**（共 10 行，`id 1641-1650`，全部 `type=buy` / `asset_type=money_fund` / `entry_status=orphan`）；全库带括号的 distinct 备注同样只有这 1 条 → 当前正则不会误伤用户手写备注。

**5. 详情面板重做。** 原 `TransactionDetailPanel.vue` 是一张扁平字段表，读起来像数据库 dump。改为**分组 section**：「交易信息 / 费用明细 / 备注 / 记录」，每组有小标题，字段改为标签在上、值在下（`max-width: 760px`，不再铺满整行）。费用未拆分时**如实显示**「未拆分（只有合计 ¥X）」，不假装有明细。

**6. 行展开手风琴（同时只展开一行）。** `el-table` 的展开列**没有** `accordion` 属性（element-plus 2.14.7 全库无此 prop），只能手写；且手写时踩到一个必须记下来的坑：

> **同步重入陷阱**：`store/expand.mjs:27` 里 `toggleRowStatus(...)` 成功后**立即**同步 `instance.emit("expand-change", row, expandRows.value.slice())`。于是「收起旧行 A」这一步会**重入**展开事件处理器；若处理器此时用「有行被收起就全都收掉」的直觉写法，会把**刚展开的新行 B 一起关掉**——表现为「点开一行，它自己立刻关上了」。
>
> **解法**：不看「谁被收起了」，而看「**这一行现在在不在已展开列表里**」。`expand-change` 的第二参数语义就是「当前**全部**已展开的行」（状态变更**之后**求值），所以「刚展开 / 刚收起」有唯一判据：在列表里 = 刚展开（其余是残留，要收）；不在 = 刚收起（什么都不做）。于是「收起旧行」触发的同步重入事件正好落进「刚收起」这一支，**自动成为空操作**——不需要任何标志位，也不需要防重入计数。
>
> 另外：`expand-change` 是联合签名（表格给 `T[]`、树形给 `boolean`），处理器必须判 `Array.isArray` 分流；无 `rowKey` 时 element-plus 用**引用相等**匹配行，所以匹配逻辑要同时支持 `a === b` 与 `a.id === b.id`。

手风琴逻辑抽成 **不依赖 Vue 运行时** 的纯模块 `expandAccordion.ts`（`planAccordion` + `createExpandAccordion`）——因为前端单测跑在 `environment: "node"` 下挂不了组件，行为逻辑必须能被直测。

> **为什么 `index.vue` 要拆**：手风琴 + 备注单元格渲染一起塞进去会让 `TransactionTable/index.vue` 涨到 **425 行**，触发 400 行页面规模门禁（新增超阈文件直接判红）。拆出 `expandAccordion.ts`（逻辑）+ `TransactionNotesCell.vue`（备注单元格渲染）后回到 **386 行**。

### 验证（v1.4 补充）

| 项 | 结果 |
|---|---|
| 后端 `tests/domains/test_transactions.py` | **41 passed**（v1.1 的详情 3 条 + 三态 5 条，v1.2 新增 `TestTransactionSummary` 6 条） |
| 汇总条公式 | `TestTransactionSummary::test_net_invested_formula_from_spec_fixture`：买入 100 / 卖出 40 / 分红 5 / 手续费 1 → 净投入 **56**（并逐项断言四个数各自可核）；`test_dividend_bucket_sums_both_codes` 钉住两码合计 |
| 真实数据核对 | 开发库副本 1512 笔：接口返回与独立 SQL 逐项一致（买入 806 / 卖出 533 / 分红 **102** / 手续费 ¥517.41 / 净投入 ¥740,947.04），见下方「分红两码」 |
| 汇总条不拿当页凑数 | `test_summary_counts_every_row_not_just_one_page`：25 笔 + `per_page=10` → 汇总 count 仍 25 |
| 前端单测 | `model.spec.ts` 17 + `transactionListModel.spec.ts` **31** + `transactionDetailOnDemand.spec.ts` 7 + `transactionSummaryWiring.spec.ts` **8** = 63 passed |
| 变异验证（守卫有效） | 删「已取不重复请求」短路 → 对应用例红；删「收起提前返回」→ 对应用例红；两处已还原 |
| `vue-tsc` / eslint / prettier / stylelint | 干净 |
| 守卫脚本 | `guard_a11y_interaction` / `guard_segmented` / `guard_mojibake` / `guard_layout_widths` / `guard_col_divider` / `guard_detail_tables` / `guard_error_envelope` 全绿 |
| **手风琴行为（v1.4）** | `expandAccordion.spec.ts` **10 条**（`planAccordion` 4 + `createExpandAccordion` 6）。其中的 `createFakeTable()` **忠实复刻 element-plus**：改完 `expandRows` 状态后**同步** emit `expand-change`、第二参数传 `expandRows.slice()`——不忠实复刻就测不出重入 bug |
| **手风琴变异验证（v1.4）** | 用**旧实现**（凭「谁被收起」判断）跑同一份用例 → `expandRows === []`（刚展开的新行被误关），**复现了「点开即关」的真 bug**；换新实现 → `expandRows === [2]`，正确 |
| **手风琴收起不重取（v1.4）** | 收起一行 → `onExpand` **不**被调用（否则每次收起都白跑一次详情接口）；由 `expandAccordion.spec.ts` 的「收起不通知容器取详情」钉住 |
| **内部标记转译（v1.4）** | `parseMigrationNote` **7 条**（`model.spec.ts`）：迁移备注 → 人话 + 日期 + 批次；普通备注原样；带括号但不匹配的普通备注**不被误判** |
| **详情按需取守卫重指向（v1.4）** | `transactionDetailOnDemand.spec.ts` 的「收起不请求」断言从 grep `index.vue` 字面量改为**结构顺序断言**（守卫位置 < 通知位置），并重指向 `expandAccordion.ts`——旧断言因实现搬家而指向失效（字面量在不在证明不了顺序），行为契约由 `expandAccordion.spec.ts` 的真行为测试接管 |
| **页面规模门禁（v1.4）** | `check_vue_size --threshold 400`：`TransactionTable/index.vue` 425 → **386 行**（拆出 `expandAccordion.ts` + `TransactionNotesCell.vue`），无新增超阈文件 |
| **全量前端单测（v1.4）** | `pnpm test:unit` → **131 files / 1769 tests passed** |
| **CSS 令牌复核（v1.4）** | 汇总卡片改用 `--text-tertiary-ink`（白底 5.34:1）；`--text-tertiary`（3.69:1）只允许作底色 / 描边 / 图形，改动文件内 `color: var(--text-tertiary)` **零残留** |
| 门禁 | `check_vue_size` 无超限；`check_view_thickness` 通过（`transactions/views.py` 按 `--report` 实测回写 85 → 95 → 100，两次都是「再加一个只读端点」，理由见脚本注释）；`check_api_conventions` 通过（221 条端点） |

---

## 附：与手机端的关系（拿了什么，没拿什么）

| 手机端做法 | 这里 | 为什么 |
|---|---|---|
| 按月/按日分节的纵向流水 | **拿**：月分组 + 月内合计，落在流水线视图 | 分节回答的是节奏，与屏宽无关 |
| 顶部「交易汇总」四宫格大数字 | **改造**：压成一行卡片（v1.2 一行横带 → v1.4 每指标一张卡，hero 数字 18px 等宽） | 手机竖屏没横向空间只能用大卡片；桌面把结论数字放大、把次要数字收进卡片，同样是「一眼看到结论」 |
| 每行右侧「›」进详情 | **不拿**：hover 出「编辑」 | 桌面没有「进入详情页」的空间成本 |
| 「清仓分析」卡 | **不拿** | 另一个功能面 |
| 「已撤单」跟在金额后 | **改造**：金额划线 + 状态列写「已撤单」 | 桌面状态有独立列，标两遍是冗余 |

**一句话自检**：配色、字体、圆角、阴影全部来自 `design.md`，所以独特性不在色板——在信息结构：**账户轴**（每行都能答「在哪」并一步跳过去）+ **月轴**（时间有节奏）+ **方向色**（颜色只表示加仓/减仓）。出门前摘掉的那件配饰，是账户色点。
