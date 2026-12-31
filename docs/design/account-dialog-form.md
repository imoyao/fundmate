# 表单弹窗：宽度档位、滚动契约与控件收口

> 范围：全站 `el-dialog`（2026-11-30 普查 60 个，其中 58 个纳入档位）。
> 起点：2026-11-07 用户反馈「弹窗太窄导致高度特别高」→ 账户族四档收口；
> 2026-11-30 用户反馈「组件宽度需要一致」→ 控件等宽 + 数字字段去步进器；
> 同日用户追问「弹窗本身的宽度还是各写各的」→ 全站四档收口（本文 §3）。
> 状态：已实现（`--dialog-width-confirm/compact/form/wide` + `.form-dialog` + `.form-controls-full`）。

## 1. 实测基线（改前，Chromium 1080×648）

「创建账户」弹窗选证券（展开现金账户 / 活期+ / 自动申购 / 销售机构 / 费率）：

| 指标 | 数值 |
|---|---|
| 弹窗尺寸 | 560 × 548（视口 1080×648） |
| body 可视高 / 内容高 | 428 / **522**（溢出 94，需滚动） |
| 控件宽 | **420**（560 − 40 内边距 − 88 标签 − 12 间距） |
| 底部按钮 | 可见（`footerVisible: true`） |
| 字段高度 | 纯下拉/输入 32；带说明文案 52~58；折叠面板约 40 |
| 1440×900 | 弹窗 560 × 642，body 522 全展开（不滚动） |

改前四个弹窗宽度：创建 **560** / 编辑 **420** / 导入建账户 **480** / 资产录入 **420**——同一族动作四种形状，无令牌。

## 2. 结论：先把「宽度」收口到档位，不做双列栅格

- **双列栅格的价值取决于标签位置**。标签左置（`label-width: 88px`）时，600px 宽弹窗的两列控件各只有
  `(600 − 40 − 12) / 2 − 88 − 12 = 174px`——机构名 / 账户名会被截断，属**制造新问题**。
- 换成标签置顶（`label-position="top"`）后每行多出约 22px 标签高度：实测字段序列按两列重排只省约 60px
  （522 → ~460），却要跨 3 个共享组件改显隐契约。**投入产出不成立**，本轮不做。
- 因此**高度问题用「限高 + 滚动 + footer 常驻」解决，宽度问题用档位解决**，两者互不替代。

## 3. 宽度档位（唯一来源：`style/colors.css`）

```css
--dialog-width-confirm: min(400px, calc(100vw - 32px)); /* 纯确认，零输入控件 */
--dialog-width-compact: min(440px, calc(100vw - 32px)); /* 短表单：单列、控件 ≤3 */
--dialog-width-form:    min(600px, calc(100vw - 32px)); /* 长表单：控件 ≥4 或需并排 */
--dialog-width-wide:    min(720px, calc(100vw - 32px)); /* 表格 / 双栏 / 批量清单 */
```

用法与 `--drawer-width` 同源（`ProductDrawer` 先例）：`:width="'var(--dialog-width-form)'"`。
四档全部自带 `min()` 窄屏回退，组件内**禁止**再写 `max-width: calc(100vw - 32px)` 之类的兜底。

### 3.1 判据：按**内容**选档，不按「原来多宽」选

改前 45 个弹窗用了 `300/400/420/440/460/480/520/560/600/620/640/680/720/800` **十四个**
互不相干的数字：同一个「删除确认」在三个页面是 400 / 420 / 400，同一张「逆回购回款表单」
是 440 / 440（一致）而「逆回购明细」是 640。数字本身没有语义，所以判据只能看内容：

| 档位 | 判据 | 典型 |
|---|---|---|
| `confirm` 400 | 没有任何输入控件，只有一段说明 + 2 个按钮 | 删除账户 / 移除自选 / 退出登录 / 离开导入拦截 |
| `compact` 440 | 单列、输入控件 ≤3、每行一个（不需要并排） | 回款（2 个输入）/ 到期日（2）/ 提醒默认值（3）/ 分组表单 |
| `form` 600 | 输入控件 ≥4，或字段必须并排，或要并排阅读多段说明 | 创建账户（10）/ 编辑交易（11）/ 定投（12）/ 对账补标（7） |
| `wide` 720 | 表格、左导航双栏、批量预览清单、列表管理 | 列设置 / 管理标签 / AI 导入 / 批量修复结果 |

**为什么是四档而不是两档**：原设计只有 `form(600)` / `compact(440)`。普查发现两档装不下
两端——300px 的「退出登录」和 800px 的「表格列显示」都被迫硬编码，而 720 这一档有 11 个
弹窗（全是表格 / 双栏），压到 600 会让 7 列表格横向滚动、撑到 800 会让表单弹窗变得空荡。
四档是「内容形态」的最小完备集；**再增第五档必须先证明现有四档装不下**。

### 3.2 归属清单（2026-11-30 全量收口，52 处）

**`form` 600（22）** —— 16 处本轮迁移 + 6 处早已是令牌

| 弹窗 | 改前 |
|---|---|
| 创建账户 `CreateAccountDialog` / 编辑账户 `EditAccountDialog` | 560 / **420** |
| 导入向导建账户 `import/CreateLedgerDialog` / 资产录入 `AssetCreateLedgerDialog` | 480 / 420 |
| 投资组合「新建」`portfolio/index.vue` / 「编辑」`PortfolioEditDialog` | **500 / 500** |
| 编辑资产 `AssetEditDialog` | **460**（9 字段塞 460） |
| 编辑交易 `TransactionEditDialog` | **520**（11 个控件） |
| 新建定投 `PlanFormDialog` | **560**（12 个控件） |
| 添加自选 `AddToWatchlistModal` | **520**（名称/编码/类型三列结果） |
| 补记扣税 `RecordTaxDialog` | **520**（金额 + 日期两列并排） |
| 编辑备注 `NotesEditorDialog` | 480（长文本） |
| 指数个性化 `IndexPersonalizationDialog` | 480（一行五个片段） |
| 对账修复族 `DanglingRefFix/Mislink/Rebuild/Remediation` | 560 / `min(560px,92vw)` ×3 |
| 批量处理 `ReconBatchDialog` / `ReconRebuildBatchDialog` | 560 / `min(560px,92vw)` |
| 回填账本 `OrphanLedgerFixDialog` | 620 |
| 对账补录 `SupplementDialog` / 赎回费率 `SellFeeRateDialog` | 600 / 600 |

**`wide` 720（11）**

| 弹窗 | 改前 |
|---|---|
| 表格列显示 `ColumnSettingsModal` | 800（左导航 + 勾选网格，内部 flex） |
| 管理标签 `TagManagerDialog` | 640 |
| AI 批量导入 `OcrImportModal` | 640（原并列的 AI 识别入库 `RecognizerImportModal` 720 / AI 识别交易 `AiImportModal` 680，已于 2026-12-08 改为页面内联面板，不再是弹窗） |
| 已填充数据 / 逆回购转换结果 `BatchFixDialogs` ×2 | 720 / 720 |
| 确认迁移 `MigrationResolveDialog` | 720 |
| 未归置数据明细 `OrphanCleanupDialogs`（14 张表） | 640 |
| 尚未加入自选的持仓产品 `HoldingGapDialog` | 640 |
| 顶部全局搜索 `lay-search/SearchModal.vue`（#4059 二轮收口：原 40vw 响应式特例迁入 wide 档） | 40vw |

**`compact` 440（20）**：回款 ×2（`CashLikeTable` / `LedgerReverseRepoSettleDialog`，440→440，
单列 4 行只有 2 个真输入，**刻意不放宽**）、到期日 `PositionMaturityDialog`（480）、
提醒默认值 `AlertSettingsDialog`（480，开关+标签+96px 数字的单行流）、
分批操作 `BatchMigrateDialog` / `MigrateDialog`（400）、重置密码（400）、
修改邮箱 / 密码 `ProfileAccountDialogs` ×2、家庭组合 `family`、现金变动 `LedgerCashEntryDialog`、
归档到账户 `PortfolioUnarchivedCard`、加入分组 / 编辑标签 / 分组表单 / 标签表单、
分组管理 `GroupManagerDialog`（2026-12-31 由 `wide` 降档：单列名称列表 + 图标操作按钮，440 够用，`#4298`）、
策略标签管理 `StrategyTagManagerDialog`、快捷筛选 `QuickFilterConfigDialog`、持仓海报 `SharePosterDialog`。

**`confirm` 400（6）**：删除账户（400）、删除持仓（420）、移除自选（400）、
归入未归置持仓（420）、退出登录（**300**）、离开导入拦截（440）。

### 3.3 例外（只有一个，不吃档位）

| 弹窗 | 为什么不吃档位 |
|---|---|
| `components/ReDialog/index.vue` | 通用弹窗**包装器**，宽度来自调用方 `props`，本身不该有宽度 |

它是非 px 表达式，守卫不会误报，因此不需要 `dialog-width-allow` 标记。
（原另一条例外 `lay-search/SearchModal.vue` 自 #4059 二轮收口起改用 `--dialog-width-wide` 令牌，已归入 `wide` 档。）

### 3.4 防回潮

`scripts/guard_layout_widths.py` 已从「只认容器 1280/1400」扩到「再认 `<el-dialog>` 内的
任意 px 字面量」，在 CI 里跑（`ci.yml` 的 layout_guard job）。它做**块级**扫描：先切出整个
开标签，再在标签内找 `width`——逐行正则只能看到 `width="520px"` 那一行、看不到它属于哪个
标签，会误伤普通 `div`，也会漏掉跨行写法。

确需例外时在开标签内加 `dialog-width-allow` 并写明理由（目前 0 处使用）。

## 4. 滚动契约（全局类 `.form-dialog`）

表单弹窗一律套 `.form-dialog`（全局样式，`style/element-plus.scss`——el-dialog teleport 到 body，
scoped 的 `:deep(.el-dialog)` 匹配不到根元素自己）：

```css
.form-dialog .el-dialog__body  { max-height: min(66vh, 560px); overflow-y: auto; }
.form-dialog .el-dialog__footer { padding-top: var(--space-3); }
```

- **footer 常驻**：高度再长也只滚 body，`取消 / 确认` 永远在视口内。
- 66vh 取值理由：1080×648 下 body 428px（刚好 4 行带说明字段），1440×900 下 522px 全展开不滚动——
  两档都不断行、不出现二次滚动条。
- 弹窗改用 `align-center`（创建账户已有），短视口下不再顶到屏幕边缘。

### 4.1 控件等宽（全局类 `.form-controls-full`）

EP 给两类控件写死了宽度：`.el-input-number{width:150px}`、
`.el-date-editor.el-input{width:var(--el-date-editor-width)}`（默认 220px）。
Tailwind v4 的 utilities 在 `@layer` 里，**无层样式优先于有层** ⇒ 字段上写 `class="w-full"`
在这两个控件上**静默失效**。2026-11-30「新建组合」实拍即此：同一内容列里
文本框 472px、数字框 150px、日期框 220px 三种宽度并排。

- 收口位置：全局类 `.form-controls-full`（`style/element-plus.scss`），挂在 `el-form` 根上，
  字段内**不再**逐个写 `w-full`（写了不生效，只会误导后来者）。
- 不要试图改 `--el-date-editor-width`：该变量由 `.el-date-editor` **自身**声明，
  在祖先上赋值会被它自己的声明覆盖，只能按控件直接写宽度。
- 存量 `.form-dialog` 用户（账户族）原先**未**改，理由是「费率是多列、撑满会变形」。
  2026-11-30 全站核对后该判断**不成立**：费率本来就一行一个，失效的 `class="w-full"`
  让它们一直是 150px（实测 4 个费率框 150 / 同列 472）。

**接入范围（2026-11-30 第二批，27 个含 `el-form` 的弹窗逐个核对）**

| 弹窗 | 处理 |
|---|---|
| `portfolio/index.vue` 新建、`PortfolioEditDialog` | #3356 已接入 |
| `CreateAccountDialog`、`EditAccountDialog`、`FeeConfigFields` | 本轮接入（费率 4 框 150 → 472） |
| `recurring/PlanFormDialog`（定投） | 本轮接入；行内「每月 N 日」用 `w-20` 容器限宽 |
| `LedgerReverseRepoSettleDialog`、`CashLikeTable` 回款弹窗 | 本轮接入（日期 220 / 利息 150 → 全宽） |
| `LedgerCashEntryDialog`、`AssetEditDialog` | 本轮接入 |
| `TransactionEditDialog`、`SupplementDialog`、`DanglingRefRemediationDialog`、`PositionMaturityDialog` | 已有 `style="width: 100%"`（inline 压得过无层），视觉本就等宽，**未动** |

接入前要确认三件事：

1. **单列**：多列栅格（并排两个字段）要先统一跨度，否则撑满会把邻居挤变形。
2. **控件在 `el-form` 内部**：`PositionMaturityDialog` 的到期日选择器在 form 外面，
   类够不到，靠它自己的 `style="width: 100%"`。
3. **行内组合**（「每月 [x] 日」、代码 + 名称）：把控件包进**定宽容器**（`w-20` / `w-40`），
   类只负责把控件填满容器，不会把整行占掉。

### 4.2 数字字段：无步进器 + 单位后缀

控件撑到 472px 后，EP 自带的步进器（`controls` 默认开启）变成负担：按钮被甩到最右端，
离数字 300px 以上，调一次要横跨整个输入框——2026-11-30「新建组合」实拍即此
（用户第一轮反馈「组件宽度不一致」，第二轮反馈「步进器离数字很远」）。

- 口径：表单里的数字字段写 `:controls="false"`。键盘 ↑↓ 仍可调（EP 内建），
  `min` / `max` / `precision` 行为不变（`150` 失焦仍钳到 `100`，`15.00` 按 ↑ 变 `16.00`）。
- 单位改常驻后缀：`<template #suffix><span class="form-unit">%</span></template>`。
  `#suffix` 由 `el-input-number` 透传给内部 `el-input`（源码 `$slots.suffix → name: "suffix"`），
  不必包 wrapper 或改 DOM；输入区宽度不受影响。
- `.form-unit` 只改字色为 `--text-tertiary-ink`：EP 给 `.el-input__suffix` 的默认色是
  图标色（供清除 / 密码眼睛用），拿来显示单位偏浅。字号继承输入文字，不单独设。
- 有后缀时 placeholder 不再承担单位，统一写 `0.00`。

## 5. 无障碍口径（本轮只做能落地的两条）

| 项 | 口径 | 处理 |
|---|---|---|
| 触控目标尺寸 | **WCAG 2.2 AA = 24×24**（2.5.8）；44×44 是 **AAA**（2.5.5） | 「仅看常用」现为 24px 行高的桌面控件，**已满足 AA**；不做 44px 膨胀（会让该字段从 58 → 78px，与压高度直接冲突）。此前把它写成「缺陷」是口径错误，此处纠正。 |
| 标签与控件关联 | 有 `for` / `id` 的字段用 `<label for>`；`el-form-item` 的 `for` 仅支持有 `id` 的控件 | 创建账户的「账户名称 / 备注」已带 `for` + `aria-required`；下拉类控件用 `aria-label`。 |
| 错误反馈 | 后端文案须可操作 | 已由 #2977 改为「计算口径不支持…；如需调整账户类型请归档后新建」。字段级定位（把错误挂到具体 form-item）留待下一轮——需要 form rules，属独立改造。 |

## 6. 验收判据

- 判据：e2e 断言创建账户弹窗宽度 `600px`（token 生效），且在 1080×648 视口下 footer 两个按钮均在视口内（`toBeInViewport`）。
- 判据：1080×648 下 `body.scrollHeight > body.clientHeight` 成立时，`body` 是唯一滚动容器（`overflow-y: auto`），页面本身不出现滚动条。
- 判据：`check_css_vars.mjs` 通过（新令牌有定义且有引用）；`guard_layout_widths.py` 通过（未新增 1280/1400 字面量）。
- 判据：代码级——全部 `el-dialog` 的 `width` 引用四档令牌：`grep -rn "dialog-width" frontend/src --include=*.vue | wc -l` ≥ 58，
  且 `grep -rn 'width="[0-9]\+px"' frontend/src --include=*.vue` 在 `<el-dialog` 标签内命中 0 处。
- 判据：守卫自检——新建一个 `<el-dialog width="520px">`（含跨行属性、`:width="'560px'"`、`:width="640"` 三种写法）
  后 `allow` 无标记时 `guard_layout_widths.py` 退出码为 1 且三处全命中；`var(--dialog-width-*)` / `width="100%"` /
  `40vw` 与带 `dialog-width-allow` 的标签不误报。
- 判据：令牌值——`--dialog-width-confirm/compact/form/wide` 四档渲染宽为 400/440/600/720（1280×820 视口），
  视口 ≤ 令牌值 + 32 时收窄为 `100vw - 32px`。
- 判据：表单弹窗内 `el-input-number` / `el-date-picker` 的渲染宽度等于内容列宽（内容列 = 弹窗宽 − 40 内边距 − 88 标签）；
  2026-11-30 实测「新建组合」600 − 40 − 88 = **472px**，改前分别为 150 / 220px。
- 判据：组合表单的两个数字字段内无 `.el-input-number__increase / __decrease`（步进器已关），
  `.form-unit` 文本分别为 `%` / `元`；键盘 ↑ 使 `15.00 → 16.00`，输入 `150` 后失焦得到 `100.00`。
  反向验证：还原这两处改动后同脚本量得步进器 4 个、`.form-unit` 缺失。
- 判据：`走查：新建定投计划 560px 弹窗内容列 440px —— 资产类型 / 每期金额 / 扣款频率 / 开始日期 / 结束日期 / 关联账户 / 备注 全部 440px；行内「每月 N 日」的数字框 80px（容器限宽）。改前日期 220、数字框 150`。
- 判据：`走查：创建账户（证券态、展开「高级设置（费率）」）佣金率 / 最低佣金 / 印花税 / 过户费 由 150px 变 472px，与账户名称等下拉同宽`。
- 判据：`扣税弹窗两列（金额 / 扣税日期）等宽：.tax-dialog__field 的 flex 为 1 1 0，.el-input-number 与 .el-date-editor.el-input 的 computed width 相等`。
- **实测边界**：组合两个弹窗（#3356）、创建账户（含展开费率）、新建定投计划做过实机测量（Chromium 1280×820 / 1440×950，注入登录态）。
  编辑账户 / 回款 ×2 / 现金 / 资产编辑 / 补录 / 扣税未逐一量——前五个走同一全局类，扣税是自己的 scoped 规则；各需独立数据桩（编辑需账本行、回款需逆回购持仓），留待下次动到对应页面时顺带量。

## 7. 不做 / 留待后续

- **双列栅格**：需先把标签改置顶并统一 3 个共享组件的字段跨度，收益 ~60px，单独开卡。
- **44px 触控目标**：AAA 级，与「压高度」目标冲突；移动端适配时整体重排再考虑。
- **字段级错误定位**：需引入 `el-form :rules` + 后端错误码映射到字段，属独立改造。
