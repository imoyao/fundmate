---
title: 组件使用规范（设计语言实现层）
---

# 组件使用规范（设计语言实现层）

> 本文件是 `frontend/design.md` 的**实现层补充**，承载「具体组件怎么用」的细节。
> `design.md` 只保留设计令牌、设计原则与全局规范（颜色/字体/间距/形状/阴影/文案基调等）。
> 组件级的 props、阈值、栅格类名、页面级约束均下沉于此，避免污染「设计语言唯一标准」。

## 强制复用清单

页面级 UI **必须复用**以下组件，禁止在各页面重新手写同类结构：

- `SectionHeader` — 区块统一标题行
- `CareerTimeline` — 基金经理职业生涯竖向时间线（`src/views/manager/components/CareerTimeline.vue`）：经理详情页与深度报告共用，段 / 空档落在同一根轴上、断点不另起文字、颜色只留给收益数字；`detailed` 开关切报告页多出来的机构类型 / 风格 / 附注。行的合并去重在 `careerTimelineModel.ts`，禁两页再各写一套彩条块（规范见 `frontend/design.md`「职业生涯时间线」）
- `MetricCard` / `MetricGrid` — 指标卡 / 指标网格
- 数值与状态展示（设计令牌强制统一，见下节）：
  - `MoneyDisplay` — 金额展示（千分位 + 涨红跌绿 + 等宽数字）
  - `RiseFallText` — 涨跌幅文本（正负号 + 涨红跌绿 + 等宽数字）
  - `ProductDisplay` — 产品信息单元格（名称 + 代码 + 类型标签，表格产品列统一）
- `AppDrawer` — **带动作的右侧抽屉通用骨架**（`src/components/AppDrawer/index.vue`）：header 固定 / body 单一滚动 / footer 吸底固定，宽度单一来源 `--drawer-width`，`nestedOpen` 统一遮罩与 `.is-dimmed` 淡化。禁各抽屉自写 `matchMedia` 宽度、双滚动或把动作埋进长内容底部（见 `frontend/design.md`「通用抽屉骨架与小卡片语言」）
  - `AssetTypeBadge` — 资产 / 账本类型胶囊（统一账本配色）
  - `PnlDualLine` — 盈亏双线（已确认 / 预估两行同显，「估」标记 + 免责 tooltip，#1104；#2140 起可传行级 `priceDate`——「已确认」tag 悬停说明「价格截至 MM-DD」，缺省无 tooltip。时点是行级精确值，禁止改做区块级聚合日期）
  - `PnlEstimateLine` — 「预估」副行（`PnlDualLine` 的组成件；主行不是 `PnlDualLine` 的列——如自选页「持仓收益」——单独复用它，#1104）
  - `RealtimeEstimateToggle` — 当日预估开关 + 轮询状态（`PnlDualLine` 的必备搭档，四页复用，#1104）
- `CardBlock` — 区块卡片容器（统一 token 卡片，禁各页手写 `bg-white rounded-2xl` 等重复样式）
- `CashLikeDetailTable` — 账外类现金逐产品明细表（全面盘点 / 账户详情共用）：列语义固定为「产品信息 / [归属账户] / 在途本金 / 累计收益 / 合计 / 笔数 / [操作]」，归属账户与行内「到期回款」按宿主开关；「在途本金」= 买入 − 已回款（不含收益、不是投入成本），表头带说明；逆回购行另带 `lots`（逐笔买入合约），回款弹窗按笔选择而不是整标的合并。两页曾各写一张表（一 el-table、一手写 `<table>`），列名与字号对不上，禁止再分开实现
- `PortfolioEditDialog` — 组合编辑对话框（编辑组合 + 关联账户，自 portfolio 详情页拆出）
- `ProductDrawer` — **产品详情抽屉唯一外壳**（自选速览 / 持仓明细 / 聚合产品详情共用）：头部（产品名 20/600 + 代码/品类胶囊/平台·主理人）、唯一锚点、区块、sticky footer 唯一出口；宽度单一来源 `--drawer-width`（`min(720px, 100vw)`），全抽屉只留 header 下沿与 footer 上沿两条线。区块标题**走 `DrawerSection`（13/500 `--text-secondary`）而非 `SectionHeader`**——后者是 16/600 卡级语义，进抽屉会与 20/600 产品名层级倒挂。禁各抽屉再自绘宽度 / 头部 / 出口（规范见 `docs/design/product-detail-drawer.md`）
- `TagManagerDialog` / `TagFormDialog` / `TagEditorDialog` — 自选标签管理（GitHub Labels 风格列表）/ 标签新建编辑轻量弹窗 / 行内标签编辑弹窗（自 watchlist 页拆出，见「自选标签弹窗」章节）
- `TemperatureGaugeCard` — 温度环形卡（探市 / 温度计 / 达报三页复用）
- `TemperatureContextCard` — 温度上下文解读卡
- `PageHeaderBar` — 页面统一页头
- `PageNav` / `PageToc` / `PageTocMenu` — 长页面页内导航的**两派形态、三个展示组件**（形态 A：`PageNav` <xl 顶部胶囊 + `PageToc` xl+ 右侧目录 rail，断点互斥；形态 B：`PageTocMenu` 页头右上角下拉、滚动后悬浮）。三者消费同一份 `usePageNav` 状态（`items / activeId / goTo`），是同一状态引擎的不同投影，不是两套实现；**选型判据、接入判据与接线模式见「长页面页内导航」章节**
- `SegmentedControl` — 分段控制器（`role="tablist"` 的「多选一、选项少 2–6」**一律**走此组件：视图 / 维度 / 档位 / 筛选 / 排序；`default` / `small` 两档 + `block` 铺满 + 可选 `count` 数量徽章；#1717 收敛、#1731 扩边到「全部手写 tablist 按钮组」，禁再用 `el-segmented`、页面自写 `.xxx-segmented` 样式块、或手写 `role="tablist"` 按钮组——**仅两类登记例外**：「分组胶囊 Tab」与「水平滑动胶囊栏」，判别见 `frontend/design.md`「Segmented（分段控制器）」的「语言边界」）
- `PnlCalendar` — 收益日历卡（**唯一**实现，welcome 嵌入卡 / 账户详情 / panorama「资产大类」三处容器共用；#1925 起带日 / 月 / 年三粒度；#1942 起**三粒度各有两形态**：`PnlCalendarGrid`（日·日历图）/ `PnlCalendarPeriodGrid`（月·12 格 / 年·投资以来每年一格，可点击下钻）与 `PnlCalendarBars`（三粒度共用的柱状几何）。格子的**七态**视觉与文案只有 `PnlCalendarTile` 一处实现，区间 / 文案 / 色深规则在 `helpers.ts`——禁止各页重写格子、柱或另起一套配色。第二轮（同日）：日历图**默认 5 列（一~五）**，周末不占格（该月有周末日不是 `closed` 时自动回 7 列）；表头多一个**金额 / 收益率**口径开关（两个口径的数都由后端下发，切换不发请求）；悬浮提示由原生 `title` 换成两个共享卡片——`PnlCalendarUnitTip`（单格：日期含星期 + 金额与收益率同显 + 态说明）与 `PnlCalendarCaliberTip`（标题行 (i)：口径 3 条 + 七态图例），气泡样式走全局 `style/el-tooltip.css` 的 `rich-tip`；`SectionHeader` 因此多了 `#info` 富内容插槽与 `infoLabel`）

  **格内数字的视觉契约（三处容器共享，改一处即全站生效）**：

  - **有数据恒定带色**：`lv-0`（数值最小档）也有底色（3% tint），无数据恒定留白。
    否则「这天收益很小」与「这天没数据」扫视时读成同一格——而「缺数据绝不能画成 0」
    正是本组件的立身之本，两类**必须**一眼可分。色深上限仍是 12%（AA 硬顶，见 `PnlCalendarTile` 注释）。
  - **无数据态的纹理要退到背景权重**：`no_price`（暂无估值）的斜纹做到 7% / 5px 周期。
    它是「要尽快被略过」的背景，不该与有数据的涨跌格抢注意力；但仍须与 `zero`（纯灰底）、
    `closed`（留白）保持可辨。
  - **格内盈亏数字字重 600**（`MoneyDisplay` / `RiseFallText` 的 `.number`，经 `:deep()` 改）。
    **只加粗、不加字号**：两个口径（金额 xs / 收益率 sm）本就同为 13px，加粗后仍然一致 ⇒ 切换口径时文字不跳动（#1942 ② 的既有约定不回归）。
  - **合计行是区间收益的落点**：金额走 `size="md"`（16px）+ `--bg-subtle` 底色带。
    用底色带而不是 `border-top` 分隔线——它紧跟在格子下面，再加横线会读成「新的一段的表头」。
  - **控件排分两组**（`PnlCalendarActionBar`）：左组三枚「切换看什么」的开关
    （粒度 / 形态 / 口径），右组「看哪一段」的区间导航，组间 `space-between`。
    四组挤在同一 `gap-2` 里时，用户分不清「切换维度」和「翻时间段」是两类操作。
    窄屏（`bp.below("sm")`）两组纵向堆叠并左对齐——继续右对齐会把导航推到无意义的空白旁。

- `ScopeBar` — 分析类页面的**页级口径切换条**（全家庭 / 单账户 / 组合），状态收口在 `useAnalysisScope`；档位选项走 `SegmentedControl`，**禁各页再手写 `el-radio-group` + `el-select` 组合**。#2595 的事故形态（面板漏传 scope、安静显示家庭级数据）由「`isReady` 未满足不取数」这条硬约束堵死，接线判据见「分析页口径」章节
- `PageFooter` / `MarketFooter` — 探市 / 温度计页脚
- `Superellipse` — 品牌 n=3 超椭圆容器（logo / 头像 / 卡片普适轮廓，禁各处手写圆角或 polygon 轮廓）
- 全站页脚：`frontend/src/layout/components/lay-footer/index.vue`
- 共享基建（composables / utils 非 UI 层）：`useEchartsLifecycle` / `getCssVar` / `useFundTradeDate` / 币种工具，见文末「共享基建」章节

组件路径位于 `frontend/src/components/{组件名}/index.vue`。

## 元素层级与标签位置（强制统一）

所有带颜色的等级 / 状态标签（`TemperatureLevelBadge`）必须固定在**卡片标题行右侧**，禁止出现在卡片中部、左下角、数字下方等位置。

- `MetricCard`：标题行右侧。
- `TemperatureGaugeCard`：标题行右侧（通过 `level` prop）。
- `TemperatureContextCard`：标题行右侧（根据 `temperature` 自动推导）。
- 任何新增指标卡：标题行右侧。

## SectionHeader · 区块统一标题行（强制复用）

- 用途：所有页面区块的标题行统一收口到本组件，**禁止各页面再手写 `<h2>/<h3>` + 分散的提示图标 / 操作按钮**。
- 结构：左侧「标题 + 可选信息图标（hover / 焦点 tooltip）」+ 右侧「操作槽（具名插槽 `#action`）」。
- props：`title`（区块标题）、`info`（信息图标 tooltip 文案，缺省则不显示图标）、`icon`（信息图标名，默认 `ep:info-filled`）。
- 与 `MetricCard` / `TemperatureGaugeCard` 标题行视觉一致（16px / 600 / `--text-primary`，右侧操作槽垂直居中）。
- **`#action` 收缩契约（#2039）**：`__action` 是 `flex-shrink: 1; min-width: 0` 的 flex 项，窄容器下**会收缩到自身 min-content 以下**。因此 `#action` 里若有**多枚控件**（最典型的反例是 `PnlCalendar`——那排粒度 / 范围 / 币种控件实测宽 588px），调用方**必须**在内层套一个 `flex-wrap: wrap` 容器承接折行，否则收缩只会把控件压扁 / 压溢出卡片，叠到左侧 ⓘ 上。反向约束：**禁止给 `__action` 写回 `flex-shrink: 0`**——那会让它恒为 max-content，把负空间全甩给 `min-width: 0` 的 title-group（正是 #2039 的根因）。宽容器下负空间为 0，两条声明均不生效，宽屏排版逐像素不变。

## 长页面页内导航（PageNav / PageToc / PageTocMenu + usePageNav）

自产品详情页 #1968 上提（2026-10-25 通用化），给「纵向区块多、一屏装不下」
的页面提供位置感——解决「往下滚不知道滑到哪」。

**一套引擎、两派形态、三个展示组件**：`usePageNav` 是唯一的导航状态与
scroll-spy 引擎（`items / activeId / goTo`、锚点扫描、跳转动画、用户接管全收口在
它和 `scrollGeometry.ts` 里）；`PageNav` / `PageToc` / `PageTocMenu` 只是把同一份
状态投影成不同 UI，**不是两套重复实现，禁止为新形态另写 scroll-spy 或锚点扫描**。
选型按下表按需取用，不必把已有页面从一派迁到另一派：

| 形态 | 组件 | 呈现 | 适用页面 | 取舍 |
|---|---|---|---|---|
| **A · 断点响应式常驻** | `PageNav`（`<xl`）+ `PageToc`（`xl+`） | 窄屏顶部胶囊、宽屏右侧 160px sticky rail，两级互斥 | 正文宽度不敏感、右侧补空不抢宽的常规详情页（组合 / 账户 / 复盘 / 智能分析） | 目录项常驻可见、随时回答「现在在哪一节」；代价是 `xl+` 固定吃掉 160px 内容宽 |
| **B · 页头下拉 + 悬浮** | `PageTocMenu` | 页头右上角下拉按钮，按钮上实时显示当前项名；页头滚出后转视口右上角悬浮（收起态为 32px 小圆标，悬停展开） | 正文宽度敏感（多列网格 / 宽图表 / 密集表格），或区块多到胶囊会挤成两行的页面（产品详情、探市深度档、产品对比） | 正文拿到完整内容宽、滚动到深处仍可点；代价是目录收进下拉、非一眼扫全 |

- **形态 A 的两级互斥**：`< xl` 用 `PageNav`（`frontend/src/components/PageNav/index.vue`，内容区顶部锚点胶囊，sticky 于页头下、横向可滑不换行）；`xl+`（≥1280）用 `PageToc`（`frontend/src/components/PageToc/index.vue`，右侧 sticky 目录 rail，宽 160px）。两者共用同一份 `items / activeId`，由父页面调用 `usePageNav` 下发。
- **形态 B 的接线与悬浮约束**（`frontend/src/components/PageTocMenu/index.vue`，2026-11 投顾组合详情重设计引入）：挂在 `PageHeaderBar` 的 `#action` 槽——悬浮判定用 `root.closest(".page-header")` 比对滚动容器上沿，脱离该祖先则逻辑失效；`evaluate()` 每帧现取页头节点（路由内重渲染会换掉页头，缓存引用会让判据停在挂载那一刻），**不用 IntersectionObserver**（页头是被滚动容器而非视口裁掉，`boundingClientRect` 是视口坐标，渐进滚动下 `floating` 永久为 false，实测见组件注释）；悬浮顶边由 `measureFloatTop()` 现算以避开吸顶工具栏。形态 B 的页面没有 `.page-nav`，`scrollGeometry.ts::scrollerProbe()` 已兜底用任一 `[id^="nav-"]` 锚点找滚动宿主，故 `usePageNav` 一行不用改。
- **形态 B 悬浮态交互（2026-12-26）**：页头内仍为点击展开；仅在滚出页头后的悬浮态启用悬停：收起态缩成 32px 圆标（标签视觉隐藏、可访问名保留），`pointerenter`（mouse/pen，触屏忽略）展开面板、`pointerleave` 后 160ms 宽限收起（跨按钮与面板 8px 间隙不断开）；点击/键盘仍是正式通道（悬停展开时点击 = 固定，移开不关；再点才收起并抑制本次 hover 重开）。开合状态机在 `src/components/PageTocMenu/useTocMenuOpen.ts`，面板是否关闭按锚点内容（id + label）判断而不是数组引用——容器内 DOM 变更会触发 `usePageNav` 重扫，引用比较会把面板自身渲染引起的重扫误当集合变化而立刻关掉面板。
- **选型一句话**：正文能被 160px rail 挤坏的（宽网格 / 宽图 / 多到胶囊折行的）用形态 B，否则形态 A；两者都先过下面的「接入判据」。
- **state 来源**：`src/composables/usePageNav.ts`——锚点**不是静态清单**，而是扫描容器内真实存在的 `nav-*` id（DOM 存在性过滤，异步到位的区块由 MutationObserver 补扫），`v-if` 整块消失的区块自动不留死链；scroll-spy / 跳转动画（每帧重读目标 rect + 末段吸附 + 停摆看门狗）/ 用户接管 / keep-alive 清理全在 composable 内（踩坑推导见该文件头）。**滚动几何（谁在滚 / 定位线 / 可滚余量）已剥离为无状态模块** `src/composables/pageNav/scrollGeometry.ts`（#2922）：它只按布局做 DOM 度量、与「哪个页面在用」无关，`usePageNav` 只剩状态机；改导航行为看前者，排查「滚动容器认错 / 定位线偏一截」看后者。页面只提供 `labels`（锚点 → 标签映射，**与区块 SectionHeader 标题逐字一致**——读屏与视觉同一套词汇）。
- **接入判据（防止无脑全站挂）**：纵向独立区块 ≥ 4 且页面明显超过一屏才接；**纯**横向 tabs / 视图切换页不接（资产总览的多维视图）。但**主体是纵向区块、tabs 在末端**的长页**可以**接——账户详情页即此形态（正文 7 个纵向分析区块，末端才是持仓明细 / 交易记录的 `el-tabs`）：tabs 区本身**不进目录**（一个锚点指不到两个 tab 中的哪一个，硬挂一个必然指错），且它是页面最后一屏，自然滚动即达。
- **接线模式**（参考 `views/asset/portfolio/detail.vue`、`views/asset/ledgers/detail.vue`、`views/asset/IntelligentAnalysis.vue`）：`PageNav` 放页头（及跨页指路条）之后；正文包一层 `__body`（`display:flex; gap: var(--space-5)`）+ `__main`（`flex:1; min-width:0`）+ `PageToc`；锚点 id 经 attribute fallthrough 挂在区块根元素上（根节点是 template 分片的组件——如 `PnlAttribution`——由调用方包一层 div 承接；多根且整块条件渲染的组件——如 `LedgerCashLikeCard`——走 `anchor-id` prop，把锚点挂在**块内**，块不渲染即消失）。
- **为什么右栏不做左栏**：全局 NavVertical 已在左（240px），双左栏视觉打架且随折叠宽度抖动（调研 `docs/working-notes/product-detail-research-2026-10-12.md` §5.2/§5.3，Agent 页 session-history 是反面先例）；右侧补空不抢宽（xl 视口下卡片仍有约 860px，图表与横向滚动表格都够用）。
- **语义**：胶囊 / rail 是「跳转」不是「切换视图」，**不挂 tablist 角色**（guard_segmented 白名单不收第三类）；rail 无视觉标题，可访问名由 `aria-label="本页目录"` 提供。
- **已接入**：形态 A —— 组合详情页（#1968）、复盘页（2026-10-25）、账户详情页（#2739，2026-10-29）、资产分析页、组合账户详情页；形态 B —— 产品详情页（2026-11 由 A 切至 B）、探市深度档（2026-12-25 接入）、产品对比页（2026-12-26 接入悬浮态悬停展开与全宽正文，不再为目录留右槽）。

## 设置页 · 单栏居中布局（D13）

面向「个人中心 / 设置」类**账户管理页**，采用 Vercel / Trae 风格的单栏居中设置页，**禁止双栏多卡散乱平铺**：

- 页外层 `max-width: 680px`（D13 原定 680 → D15 覆写 960 → **D17 回覆写 680px 定稿**，以 D17 为准）+ `margin: 0 auto`，顶部用 `PageHeaderBar` 统一页头。
- 纵向区块（如 个人资料 / 账号安全 / 退出登录）用「卡片（`settings-card`）+ `SectionHeader` + 设置行」组织；卡片间 `gap: var(--space-5)`。
- **设置行（`setting-row`）**：一行为一个独立设置项，结构 = 左侧 `label + desc`（`flex-basis:160px`，desc 用 `--text-tertiary`）+ 右侧主操作区（`justify-content:flex-end`）。行内分割线用 `--border-subtle`，行高 ≥ 48px 保证热区。
- 响应式：≤640px 时行内改为上下堆叠（label 在上、控制在下方）。
- 参考实现：`frontend/src/views/profile/index.vue`。

## 果冻胶囊按钮组（D13）

用于**多选一、且选项数量少（2–6）**的紧凑选择（如头像画风选择、手动录入的买/卖类型）。具弹性回弹的胶囊按钮，是"温暖极简主义"的交互签名。

- 形状：胶囊（`border-radius: var(--radius-pill)`），透明底 + 1px `--border-default` 边框。
- 未选中：`color: var(--text-tertiary)`，hover 提到 `--text-primary`、边框 `--brand-400`。
- 选中：`color: var(--brand-700)` + `background: var(--brand-100)` + 边框 `--brand-400` + `box-shadow: 0 1px 3px rgb(0 0 0 / 6%)`。
- **弹性动画**：选中态触发 `style-pop` 关键帧（`scale 1→0.92→1.05→0.97→1`），`:active` 收缩 `scale(0.92)`；缓动统一 `cubic-bezier(0.34, 1.56, 0.64, 1)`；`transform-origin:center` + `will-change:transform`，加 `transform: translateZ(0)` 避免模糊。
- `:focus-visible` 必须有 `--focus-ring`。
- 参考实现：`frontend/src/views/profile/components/ProfileAvatarStyleGrid.vue`（`.style-card--active` + `@keyframes style-pop`，`role="radiogroup"` / `role="radio"`）、`frontend/src/views/asset/investment/manual/index.vue` 的 `:deep(.el-radio-button__inner)`。

### 与 `SegmentedControl` 的边界（#1731 定稿）

两者都是「多选一、选项少」，**按「切换看什么」还是「填写是什么」分工**，不可互替：

| | `SegmentedControl` | D13 果冻胶囊 |
|---|---|---|
| 语义 | `role="tablist"` / `role="tab"` —— **切换视图**（同一份数据的另一种切法：维度 / 档位 / 筛选 / 排序 / 面板） | `role="radiogroup"` / `role="radio"` —— **表单取值**（买/卖、头像画风，是提交内容的一部分） |
| 选中态 | 软按钮：`--brand-100` 底 + `--brand-700` 字，**无边框** | 软按钮 + 1px `--brand-400` 边框 + `style-pop` 弹性回弹 |
| 形态 | 胶囊项（`--radius-pill`）平铺，固定选项表、不横向滚动 | 胶囊项，或卡片网格（头像画风为 `style-card` 网格） |
| 落点 | `frontend/src/components/SegmentedControl/index.vue`（唯一实现） | 各表单页内联（无独立组件；**不属**守卫第 ③ 条的回潮） |

> **#1731 收敛记录**：`views/explore/components/ExploreDetailPanel.vue` 原有两个手写 `.rank-switch`
> 「D13 果冻胶囊」块，实为**切换看什么**（排行分类 / 排行视图），已按本边界迁到 `SegmentedControl`。
>
> ⚠️ **本节旧稿的两处失效引用（2026-09-27 修正）**：① `views/profile/index.vue` 的 `.style-capsule`
> **全仓已无**（头像画风已拆为 `ProfileAvatarStyleGrid.vue` 的卡片网格）；② 旧稿把
> `manual/index.vue` 写作独立参考，其实它是 `el-radio-button` 的 `:deep` 覆盖，**不是**手写胶囊。

### 什么时候**不该**有切换（#2739 登记）

`SegmentedControl` 用于「同一份数据的另一种切法」。但**若被切换的选项由上下文唯一确定，
切了等于没切**，就该由上下文决定、不给控件。

判据：**选项能否由作用域对象自身的属性推导出来？** 能 ⇒ 不给切换控件。

实例（`PositionStructurePanel`）：账户是基金账户还是股票账户由 `ledgers.ledger_type`
确定 ⇒ 账户级下「股票 / 基金」两个视角只有一个有意义，**不渲染切换**；组合级 / 家庭级
跨类型账户混合，切换仍有意义 ⇒ 保留。口径细则见
`docs/spec/position-structure-view-by-ledger-type.md`。

> ⚠️ **同样是 `SegmentedControl`，语义不同要区别对待**：
> `PositionStructurePanel` 切的是「**看账户的哪一面**」（资产类别视角）——被上下文唯一确定 ⇒ 收敛；
> `PenetrationPanel` 切的是「**用哪套标准看同一件事**」（证监会门类 / GICS 分类体系）——
> 两套标准都有意义、与账户类型无关 ⇒ **保留**。
> 判别问句：**「换个切法，看到的是不是同一件事？」** 是 ⇒ 保留；不是（换了一面）⇒ 看能否由上下文确定。

## 分段控制器 vs 相邻「多选一」语言（#1731 登记）

仓库里「多选一」的控件有三套**合法**语言 + 一套被禁的回潮。判定顺序：

| # | 语言 | 判别特征 | 归谁 |
|---|------|----------|------|
| 1 | **分段控制器** | `role="tablist"`；选项少（2–6）、固定、**平铺不滚动**；「切换看什么」 | `SegmentedControl`（唯一实现，强制复用） |
| 2 | **分组胶囊 Tab** | 横向滚动的**分组导航**；选中态多一道 `--brand-400` 边框、hover 加深到 `--brand-200`；配 `--border-subtle` 分割线；可带数量徽章 | 保留手写，规范见 `frontend/design.md`「分组胶囊 Tab」；参考 `views/asset/watchlist/components/FilterGroupTabs.vue`、`views/explore/index.vue` 的 `.panel-switch` |
| 3 | **水平滑动胶囊栏** | **二级筛选**（状态 / 子维度）；`overflow-x: auto` **严禁换行** | 保留手写，规范见 `frontend/design.md`「Filter & Selection」第 2 条；参考 `views/asset/favorites/components/RoadFilterBar.vue` 的 `.road-pills--scroll` |
| 4 | **D13 果冻胶囊** | `role="radiogroup"` / `role="radio"`；「填写是什么」的表单取值 | 保留手写，见上节「果冻胶囊按钮组（D13）」 |
| ❌ | 手写 `role="tablist"` 按钮组 | 不属 #2 / #3 的任意形态 | **回潮**，由 `scripts/guard_segmented.py` 拦截（按类名白名单放行 #2 / #3） |

> **分水岭一句话**：**选项多到需要横向滚动 ⇒ 胶囊栏（#2 / #3）；能平铺 ⇒ 分段控制器（#1）。**
> 语义上 #1 / #2 / #3 都是「切换看什么」，#4 是「填写是什么」。

## 分析页口径 · ScopeBar + useAnalysisScope（#3287）

「用哪个范围看这份分析」（全家庭 / 单账户 / 组合）是**页级主控**，不是某个区块的局部开关。
组件 `ScopeBar`，状态 `composables/analysisScope`（`kind` / `id` / `epoch` / `isReady` /
`scopeProps` / `scopeQuery`）。两条入口翻译函数在同一文件里，**禁止各页再写三元**：

| 出口 | 产出 | 谁用 |
|---|---|---|
| `toScopeProps(kind, id)` | `{ ledgerId?, portfolioId? }` | 面板型组件（`PositionStructurePanel` / `PenetrationPanel` / `PnlAttribution` …） |
| `toScopeQuery(kind, id)` | `{ scope, ledger_id?, portfolio_id? }` | 直接调 API 的区块 |

### 四条硬约束

1. **档位只能在「整页每一块都算得出来」时才摆出来。**
   `useAnalysisScope({ kinds })` 收窄可选项。摆出组合档而页面上有 4 块返回「不支持」，
   用户读到的是半成品；反过来让那几块偷偷退回家庭级，就是下面第 2 条。
2. **不支持的档位不渲染数字，绝不退回家庭级。**
   `toScopeProps` 在「未选对象」时返回 `{}`，而 `{}` 在面板里**就是家庭级**——所以
   取数前必须先问 `isReady`，`false` 时清空数据并显示「选择账户后取数」。
   这是 #2595 事故（面板漏传 scope、安静显示家庭数据）的正面堵法。
3. **切换器吸顶，不塞 `PageHeaderBar` 的 action 槽。**
   页头会滚走；口径错了整页都错，它必须一直在视野里。吸顶容器底色**只能用
   `--bg-surface`**——内容区底两主题不同源（浅 `--bg-warm` / 暗 `#020409`），
   写 `--bg-page` 必在一侧切出矩形色带。
4. **异步回写要比对 `epoch`。**
   切档时 N 块并发重取、返回顺序不保证。区块记 `const e = epoch.value`，
   回写前 `if (e !== epoch.value) return;`。单块自己防抖解决不了跨块的顺序错乱
   （会出现「XIRR 已是账户级、曲线还是家庭级」的中间态，而两者都看着正常）。

### 视觉

- 档位走 `SegmentedControl`（`size="default"`）。**不用 `el-radio-group`**：实心品牌底
  本仓实测 3.02:1 不达 AA，且与同页真实主按钮撞脸（裁决见 `SegmentedControl` 文件头）。
- 右侧一行 `--text-label` 小字说明**实际取到了什么**（「16 个账户合计」「该账户快照 68 天」），
  与档位按钮（说明**意图**）分工：意图 ≠ 事实，两者不等时以事实为准。
- 窄屏整行折行、不横向滚动（三档 + 一个下拉不会溢出；硬塞滚动会让最后一项点不到）。

## Superellipse · 品牌超椭圆容器（D15，强制复用）

logo、头像、卡片等需要品牌轮廓的容器，**必须复用** `Superellipse` 组件，禁止各处手写 `border-radius` 圆角或 SVG polygon 轮廓（品牌 n=3 超椭圆在「直线→曲线」过渡点是连续曲率，视觉比圆形圆弧更柔和，是设计语言「温暖极简」的形状签名）。

- 名称：`Superellipse`（`frontend/src/components/Superellipse/index.vue`）。
- props：`power`（超椭圆指数 n，默认 3；越大越接近直角方形，`2` 即标准圆）、`points`（采样点数，默认 128，越多越平滑、SVG 字符串越长）。
- slot：被裁剪成超椭圆的内容（不限定单元素）。
- 实现方式：**SVG `<polygon>` 黑底超椭圆 → `mask-image`（data-URI SVG）**，全浏览器（含旧 Webkit，带 `-webkit-` 前缀）、像素级、可响应尺寸、无 DOM 剪裁 id 冲突。原理调研见组件头注释（弃用 CSS Houdini Paint worklet / 非 Web 的 smooth-corner-rect）。
- 尺寸由使用方通过 class 控制（如 profile 头像 `.avatar-frame` 88px），组件本身不预设尺寸。
- 参考实现：`frontend/src/views/profile/index.vue` 头像容器（`<Superellipse :power="3">` 包裹 `avatar-frame`）。

## 12 列栅格与容器层级（设计草案 · 未落地）

> ⚠️ **状态：布局意图，从未实现，短期内也不打算实现（#1506 核实，2026-09-16 复核）。**
> 本节提到的 `.block-shell` / `.grid-12` / `.col-4` / `.col-8` **全仓零实现**，
> 也不应当被当作待办清单去照做。
>
> 补充说明两处旧文稿的错误，勿再引用：
>
> 1. 旧版写「每层 `MetricGrid` 内部必须 `:columns="12"`」——**该 prop 根本不存在**。
>    `MetricGrid` 曾声明 `columns`，但 template 与 style 从未读取它（纯死 prop），
>    已于 2026-09-16 删除；该组件走 flex 自均分，本来也不接受列数控制。
> 2. 旧版把「内容宽度 1280px」写成事实标准——**只对内容列成立**，外壳另有 1400px 一档，
>    详见下方「实际生效的容器约定」。

**实际生效的容器约定（写代码照这条，不要照本节上方的草案）**：

- **内容列宽度**：`--layout-content-width`（当前 1400px，**#1548 起与外壳同宽**）+ 横向 `--space-standard`(24px) + `margin: 0 auto`。
  唯一来源是 `frontend/src/style/colors.css`，页面里**禁止**写死 `1280px` / `1400px`（CI 守卫拦截）。
- **外层壳宽度**：`--layout-shell-width`（当前 1400px），用于 `.main-content` / `AppFooter` / `MarketHeader`。
  两档已由 #1548 **收敛为一档 1400px**——原先 1280 / 1400 并存导致的「探市页页头与内容区左右边缘错开 60px」随之消失。
- **区块**：`SectionHeader` + `CardBlock`；两者间距由外层容器 `display:flex; flex-direction:column; gap: var(--space-section)` 控制（见 `.inventory-shell`）。
- **栅格**：直接用 Tailwind 响应式栅格（`grid` + `grid-cols-*` + `gap-*`）。**不再计划**引入第二套 `.grid-12` 栅格工具类。

下列内容仅保留为布局意图，供未来若做整体重构时参考：

页面区块建议采用「区块卡外套 + 卡内指标块」两级容器的布局意图，列宽仅允许以下组合：

- **8 + 4**：左侧主内容（如温度仪表 / 机会清单 / 概览 4 宫格）占 8 列，右侧辅助（如可转债温度 / 心理账户 / 操作卡）占 4 列。
- **4 + 4 + 4**：三类并列指标的窄列布局（如市场宽度 / 大类资产 / 资产与持仓每组 4 象限）。
- **12**：单一整块（极少见）。

提案中的实现方式（待落地，非现状）：

- 页面外层用 `.block-shell` 包裹 `SectionHeader` + 内容区；块与块之间 `gap: var(--space-5)`（24px，注意：原文档曾误写为 `--space-7`，该 token 在 Spacing 章节未定义，已统一为 `--space-5`）。
- 内容区用 `.grid-12`（`display:grid; grid-template-columns: repeat(12, 1fr); gap: var(--space-5)`），子项用 `.col-4` / `.col-8`（`grid-column: span N`）。
  （已废弃：旧稿要求给内层 `MetricGrid` 传 `:columns="12"` —— 该 prop 已于 2026-09-16 删除，见本节开头说明。）
- 响应式：≤960px 时所有 `.col-4 / .col-8` 退化为 `grid-column: span 12`。
- **心理账户**等次级区块应补充「区块卡外套」（`SectionHeader` + 卡片容器），与「财务晴雨表」等主区块视觉对齐，禁止裸列表直接铺在页面上。

## MetricCard · 指标卡（统一数字排布）

结构：`标题（小字 secondary）` → `大数字 + 小单位 + 等级标签` → `副文案（可选）`

| 元素 | 字号 | 字重 | 颜色 | 说明 |
|------|------|------|------|------|
| 标题 | 13px | 500 | `--text-secondary` | 指标名 |
| 数字 | 28px（featured 36px） | 700 | `--text-primary` | 等宽字体 `--font-mono` |
| 单位/符号 | 14px（featured 16px） | 500 | `--text-tertiary` | 与数字**同行**基线对齐，禁止换行 |
| 等级标签 | —— | —— | 复用 `TemperatureLevelBadge` | 固定于标题行右侧 |
| 副文案 | 12px | —— | `--text-tertiary` | 使用客观、专业的金融术语，禁止口语化 |

- 卡片：`--bg-card` + `--border-light` + `--radius-lg` + `--shadow-raised`，padding 16–18px。
- 禁止各页面单独定义 `.mini-card` / `.primary-value` 等同类样式。
- **`tip`（口径问号，2026-12-21 / CNB #1864）**：标题旁一枚 `ep:question-filled`，
  `el-tooltip` 悬停一句、`cursor: help`、键盘可聚焦（`tabindex="0"` + `aria-label`）。
  用在「**离开它数字会被误读**」的指标上（口径 / 窗口 / 来源不同），
  **口径说明不再写进 `caption`** —— `caption` 只留事实（更新时间、「在任 3 只」这类）。
  判据与反例见 `frontend/design.md`「口径说明放哪儿：问号悬停，不进页面正文」。

## MetricGrid · 指标网格

- `display: grid; grid-template-columns: repeat(auto-fit, minmax(min(var(--metric-basis), 100%), 1fr))`，`gap: var(--space-compact)`。
- 普通子项占 1 列，`.metric-card--featured` / `.gauge-card--featured` 跨 2 列。
- 每列等宽；末行条目不足时右侧留空列，**不再由 flex-grow 把剩余卡拉成上一行的 2 倍宽**（#3272）。
- `--metric-basis` 三档：默认 `200px`、`<1024px` → `240px`、`<640px` → `100%`（每行一张卡）。featured 在手机档、或容器窄于 `496px`（放不下两列）时收回为跨 1 列；响应式块必须写在基础声明之后（#1576）。

## PnlDualLine · 盈亏双线（#1104）

两条口径**两行同显**，不合并、不互相覆盖：

| 行 | 口径 | 数据源 | 展示 |
|---|---|---|---|
| 主行「已确认」 | T-1 确认净值 / 最近交易日收盘价 | 后端 `positions.current_price`（`position_price` job 回写） | `MoneyDisplay` + 口径标签 |
| 副行「预估」 | 盘中实时行情估算 | 前端 `useRealtimeQuotes`（天天基金估值 / 腾讯行情） | 「估」徽章 + `MoneyDisplay`，或不可用提示 |

- props：`confirmed` / `estimated`（`null` 即无值）/ `hint`（预估不可用时的提示文案）/ `size`（`sm` \| `md`）。
- **拿不到真实行情时不显示数字**：引擎降级到后端静态价时 `source === "static"`，那等于确认口径本身，同显会出现两行一模一样的数——由 `usePositionValuation.estimatedPnl` 拦掉。
- 「估」徽章是唯一视觉锚点（`--brand-100` 底 + `--brand-700` 字），**必须**带免责 tooltip（文案 `ESTIMATE_DISCLAIMER`）；调用方同时应在区块标题的 `info` 里给出 `PNL_DUAL_SCOPE_TIP`。
- 预估覆盖范围 = 调用方传入的持仓集合（当前页），**禁止**在分页表格上做跨页预估汇总。

### 接线清单（每接一处都要齐的四件事）

用到 `PnlDualLine` 的页面**必须**同时提供开关入口，否则副行永远停在「未开启实时估值」＝功能等于没接线：

| # | 事项 | 落点 |
|---|---|---|
| 1 | `usePositionValuation(positionsRef)` 建实例 | 页面 setup 顶层（**必须在 await 之前**，内部注册了 watch 与生命周期钩子） |
| 2 | 盈亏列换 `PnlDualLine` | 列宽 ≥ 160px；去掉该列的 `show-overflow-tooltip`（两行组件会被截成一行文本） |
| 3 | 开关 + 状态 | `<RealtimeEstimateToggle>`（自 `views/asset/inventory/` 上提为共享组件）；无 `SectionHeader` 的容器里就地放标题行右侧 |
| 4 | 口径说明 | 区块 `SectionHeader` 的 `info` 或开关旁的小字 tooltip，文案统一 `PNL_DUAL_SCOPE_TIP` |

- **模板不会解包嵌套 ref**：`:enabled="valuation.realtime.enabled"` 传过去的是 Ref 对象（恒为真）。用 `usePositionValuation` 返回的顶层别名（`estimateEnabled` / `estimateStatus` / `estimateUpdatedAt`）解构后直接绑定即可。
- 已接线（`PnlDualLine` 形态）：全面盘点「持仓明细」、账户详情「持仓明细」Tab、组合详情「持仓明细」、策略分析（分组表）。

#### 例外形态：主行不是 `PnlDualLine` 的列（自选页「持仓收益」）

自选页的主行是 `MoneyWithRatio`（金额 + 百分比二合一），塞不进 `PnlDualLine`，于是**只复用副行**
`PnlEstimateLine`，且**不新建轮询实例**——该页已有实时链路（`useWatchlistValuation`），
在 renderer 里读 `ctx.getValuationItem(symbol).pnl` 即可（引擎按注入的 `costPrice × quantity`
算好的值，重算就是养第二份口径）。要点：

- 开关声明式写在列定义上（`columnDefs` 的 `props.estimatePnl`），不在 renderer 里硬编码列 key；
- 三个门槛缺一不可：实时已开启、`source === "realtime"`（引擎会把行情不可达回退成静态价，
  那就是「已确认」口径本身）、`holding_cost_price > 0`（成本价缺失时引擎的 `pnl` 会退化成「市值全额」）；
- **不复述提示**：高密度表格不逐行写「未开启实时估值」（该页汇总条上本就有开关与状态）；
  拿不到预估就只渲染原来的两行；
- 该列会因此变成**三行**，行高 +约 15px（主副组距改用 `var(--space-1)` 后 +2px，#2210；`.el-table__row` 的 height 是最小高度语义）。
  这是「开启实时估值」这一 opt-in 模式的代价，默认态不受影响。

## CardBlock · 区块卡片容器（强制复用）

- 用途：区块卡（`SectionHeader` + 内容区）的统一容器，**禁止各页面手写 `bg-white rounded-2xl p-6 shadow-sm border` 等重复样式**。
- 结构：纯容器 `<section class="card-block">` + 默认插槽；与 `SectionHeader`、`MetricCard` 卡片视觉一致（`--bg-card` + `--radius-lg` + `--border-light` + `--shadow-raised` + `--space-standard` 内边距）。
- 间距由使用方通过 class 控制（如 `class="mb-6"`），组件不预设外边距。
- **判定「区块卡」**（#1547 T3.1）：元素自身承载 `SectionHeader`（或等价标题行）且属页面级区块 → 必须走 `CardBlock`。
  以下属**卡内元素**，**不走** `CardBlock`，但仍须 token 化、禁字面量圆角：栅格内的列表项卡（`.holding-card` / `.asset-card`）、
  状态提示条（`.state-hint`）、面板内信息条（`.asof-bar` / `.bond-yield`）、引导横幅（`.auth-guide__inner`）。

## PortfolioEditDialog · 组合编辑对话框（强制复用）

- 用途：编辑组合基本信息（名称 / 目的 / 描述 / 目标收益率 / 目标金额 / 目标日期 / 基准指数）+ 关联账户（未关联排前、组合名映射、保存时 diff 出 unlink/link）。
- props：`modelValue`(v-model 显隐)、`portfolio`(`PortfolioDetail | null`，须为完整详情)、`linkedLedgerIds`(`number[]`，当前已关联账户 id)。
- emits：`update:modelValue`、`saved`（保存成功后触发，**由父页面负责重新拉取详情**）。
- 说明：账户关联 diff（unlink/link 逐个调接口）当前仍在前端实现，已记技术债务（后端应提供原子化更新接口），见对应 issue。
- 参考实现：`frontend/src/views/asset/portfolio/detail.vue`。

## PortfolioCard · 组合列表卡（强制复用，2026-10-30 重设计）

- 用途：投资组合页（`/asset/portfolios`）栅格里的单个组合卡。**禁止页面再手写这批样式**（重设计前就是内联在 `index.vue` 里的一段 Tailwind 拼装）。
- 路径：`src/views/asset/portfolio/components/PortfolioCard.vue`（展示口径 `portfolioCardModel.ts`）。
- props：`item`(`PortfolioItem`，后端 `list_portfolio_cards` 聚合字段)；emits：`open`(id)、`delete`(id)。路由留在页面，卡片不碰 router。
- 结构与字阶（每一层都要有 label——「只有数字」是重设计前的核心问题）：

  | 区块 | 内容 | 字阶 / 颜色 |
  |---|---|---|
  | 卡头 | 组合名（截断 + `title` 全名）+ 目的徽章 | 名 16px/600 `--text-primary`；徽章 13px/500 `--text-secondary` on `--bg-soft` + `--radius-pill` |
  | 主指标 | label「持仓市值」+ 金额 | label 13px/500 `--text-secondary`；金额 24px/600 `--text-primary`（`MoneyDisplay size="lg"` + `.number` 覆写 600） |
  | 次指标 | label「累计盈亏」+ 金额 + 比例胶囊 | 金额 16px 涨跌语义色（`--color-rise-ink` / `--color-fall-ink`）；比例 14px 同色，胶囊底 `--bg-soft` |
  | 分隔线 | 1px `--border-light` | — |
  | 元信息 | `N 个账户 · M 只持仓` | 13px/400 `--text-tertiary-ink` |
  | 目标达成 | label + 百分比 + 4px 进度条（仅 `target_progress != null` 渲染） | label 13px `--text-tertiary-ink`；百分比 13px/600 `--text-primary`；填充 `--brand-500` |

- **主数字为什么不是品牌色**（owner 问过）：品牌暖红在本站同时是涨色（design.md 设计原则 4），拿它当金额主色会被读成「这个组合在涨」；金额是陈述句，颜色只留给涨跌语义。主数字的权重由 24px/600 + 独立成行 + 上下留白承担，卡片里唯一的彩色是盈亏，反而是它更「主」的原因。需要品牌色时走 `--brand-ink`（白底 5.86:1 达 AA），**不要**用 `--brand-700` 作文字。
- **达成率两条口径**：数字不封顶（144% 就说 144%），进度条封顶 100%（条只答「满没满」）。`null` 不是 0（没设目标 ≠ 达成 0%），整块不渲染。
- 删除按钮：默认 `opacity: 0`，hover / `:focus-within` 显现，`@media (hover: none)` 常显。常驻红色圆钮会抢主数字的注意力，且删除是低频破坏性动作。
- 卡片容器：`--bg-card` + `--border-light` + `--radius-card` + `--shadow-raised`；hover 换 `--border-default` + `--shadow-float` + `translateY(-2px)`；内边距 `--space-standard`，块间距 `--space-compact`（重设计前是 20px 内边距 + 8/4/12px 混排，观感「挤」）。

## 自选标签弹窗（业务共有组件）

### TagManagerDialog · 标签管理弹窗（GitHub Labels 风格）

- 用途：自选标签的「列表管理」（展示 + 删除 + 调起新建/编辑），自 `watchlist/index.vue` 拆出的共有组件。
  交互参考 GitHub Labels，但套用多多贝设计语言：**白底卡片列表 + 顶部搜索/新建，与「表单填写」彻底解耦**。
- 路径：`src/components/Watchlist/TagManagerDialog.vue`。
- 视觉框架（强制统一，禁止偏离 design.md）：
  - 容器：白底（`--bg-card`）卡片，圆角 `--radius-lg`(16px)，列表行间用 `--border-light` 浅色分割线。
  - 顶部：左侧 `el-input`（胶囊 `--radius-pill`）+ 右侧 `--brand-700` 实心「新建标签」主按钮（替代原底部操作区）。
  - 列表行高：`min-height: 46px`（约 44–48px），hover 行底色变深（`--bg-soft`）。
  - 名称列：用 `--radius-pill` 胶囊底色展示标签色 + 名称（`tag-pill`，底色为标签色 + 低透明度、文字用原色）。
  - 统计列：展示「N 个资产」（父组件传入每个标签被多少资产引用）。
- props：`modelValue`(v-model 显隐)、`allTags`(全部标签)、`tagUsage`(标签 id → 使用计数 `Map<number, number>`，`>0` 表示被资产使用、禁止删除，父组件基于当前列表计算)。
- emits：`update:modelValue`、`tags-changed`(增删改标签后触发，父组件刷新标签列表)。
- 新建/编辑**不在列表内嵌表单**，统一调起 `TagFormDialog` 轻量弹窗（行内操作默认隐藏、hover 显现：编辑=次级色、删除=`--color-danger` 幽灵态）。

### TagFormDialog · 标签新建/编辑轻量弹窗

- 用途：单个标签的「名称 + 颜色」编辑，与列表管理彻底解耦（GitHub Labels 思路）。由 `TagManagerDialog` 在点击「新建标签」或某行「编辑」时调起，回填原 name/color。
- 路径：`src/components/Watchlist/TagFormDialog.vue`。
- 内容：一个 `el-input`（名称，带字数上限/计数）+ 预设色圆点（复用 `PRESET_TAG_COLORS`）+ 底部「取消 / 保存」。
- props：`modelValue`(v-model 显隐)、`tag`(待编辑标签，`null` 表示新建)。
- emits：`update:modelValue`、`saved`(保存成功后触发，父组件刷新标签列表)。
- 内部按 status `409` 提示「该标签已存在」。
- 颜色域（强制统一）：预设色来自 `constants/watchlist.ts` 的 `PRESET_TAG_COLORS`（莫兰迪色系：低饱和、灰调柔和、区分度高，共 12 色），默认色 `DEFAULT_TAG_COLOR` 取色板第一项（珊瑚红 `#e07a6b`）。
  - 表单内除「点选色板」外，提供一个「随机」圆点按钮：调用 `randomMorandiColor(usedColors)`，**不是纯随机**，而是先从色板中排除已用色、再从剩余候选里随机挑一个，保证范围可控 + 用户可读性 + 界面区分度。
  - 后端 `color` 字段仍接受任意合法 hex（不强制色板），色板仅作「可选 / 默认 / 受控随机」来源。

### GroupManagerDialog / GroupFormDialog · 分组管理（与标签同构）

- 分组与标签功能基本同构（都只是「名称 + 颜色」的命名实体），因此分组管理**完全沿用标签的 GitHub Labels 风格组件**，保持设计语言统一，禁止在 `watchlist/index.vue` 内联分组管理 UI。
- `GroupManagerDialog.vue`：路径同 `TagManagerDialog`。白底卡片列表 + 顶部「搜索 + 新建分组」，宽度走 `--dialog-width-compact`（单列名称列表，440 够用；2026-12-31 由 wide 降档，#4298）。`allGroups` 仍含系统分组（`is_system=true`），但弹窗**只列自定义分组**——系统分组固定在前、不可改，不在此出现。行 = **整行可拖拽**（行内按钮区除外，由 sortablejs `filter` 排除）+ 左侧抓手做键盘入口（↑↓ Home/End）、名称胶囊（颜色底）、弱化计数（`N 项`）、hover 显现图标「编辑 / 删除」。列表限高滚动、搜索过滤；新建按钮常驻列表外。
- `GroupFormDialog.vue`：路径同 `TagFormDialog`。名称输入 + 预设莫兰迪色板点选 + 受控随机取色（复用 `PRESET_TAG_COLORS` / `randomMorandiColor`），无 description 字段（后端分组模型无该字段，与标签保持一致取舍）。
- 父组件（`watchlist/index.vue`）通过 `@groups-changed` 刷新 `allGroups`；分组 tab 行仅做展示与切换，增删改一律收口到这两个组件。

### TagEditorDialog · 行内标签编辑弹窗（资产维度）

- 用途：为单个自选资产**添加 / 移除**标签（资产维度的标签归属），自 `watchlist/index.vue` 拆出的共有组件。注意与 `TagFormDialog`（标签维度的新建/编辑）职责不同，二者不可混淆。
- 路径：`src/components/Watchlist/TagEditorDialog.vue`。
- props：`modelValue`(v-model 显隐)、`item`(当前自选资产 `WatchlistItem`)、`allTags`(全部标签)。
- emits：`update:modelValue`、`saved`(保存成功后触发，父组件负责刷新列表与标签)。
- 内部按 `item.tag_ids` 排除已选，`availableTags` computed 提供可添加的标签。

> 自选 × 探市边界结论：探市页（/explore）是引流沙盒（未登录 localStorage 草稿，仅「看 + 轻收藏」），
> 自选页是权威管理（后端 API + 标签/分组/批量/OCR）。两者表格**刻意不共用**（产品边界不同）；
> 共享的是底层 composable（`useAssetSearch` / `useRealtimeQuotes` / `useAuthState`）。
> 标签相关能力集中在本组组件，未来若探市页或其它页面需要标签管理，直接复用本组组件。

## 数值与状态展示组件（设计令牌强制统一）

金额、涨跌幅、资产类型等「带色彩的敏感数值」是设计语言最易串味的区域。**必须复用以下组件，禁止各页面手写 `+ / -` 拼接、`style="color:red"` 或裸 `<span>` 拼数字**。

### 涨红跌绿（强制规则）

- 涨 = 红（`--color-rise`），跌 = 绿（`--color-fall`），零 = 灰（`--text-secondary`）。
- 数字一律等宽（`font-variant-numeric: tabular-nums` + `--font-mono`），保证列对齐与位数稳定。
- 该语义仅由下方组件承载，页面不得自行定义涨跌色。

### MoneyDisplay · 金额展示

- 用途：货币金额（市值、收益、成本等）。自动千分位、`¥` 符号、正负号、零值统一 `¥0.00`。
- props：`value`、`currency`(默认 ¥)、`showSign`(默认 true)、`showCurrency`(默认 true)、`precision`(默认 2)、`autoColor`(默认 true)、`customColor`、`suffix`、`size`(xs | sm | md | lg | xl | hero)。
- 尺寸严格映射设计令牌：hero→`--text-hero`(48px)、xl→`--text-display`(32px)、lg→`--text-title`(24px)、md→`--text-body`(16px)、sm→`--text-small`(14px)、xs→`--text-label`(13px)。

### RiseFallText · 涨跌幅文本

- 用途：百分比 / 比率类涨跌（涨跌幅、偏离度等）。默认后缀 `%`，自动正负号与涨红跌绿。
- props：`value`、`suffix`(默认 %)、`showSign`(默认 true)、`precision`(默认 2)、`autoColor`(默认 true)、`customColor`、`size`(sm | md | lg)。

### MoneyWithRatio · 金额(主) + 比例(辅) 组合展示

- 用途：金额与对应比例的「主次双行」展示，避免页面手写「数字 + 比例」堆叠导致主次颠倒。典型场景：自选页「持仓市值 / 持仓收益 / 添加后涨幅」等列（金额为主、比例为例，金额在上、比例在下）。
- 设计约束（强制）：主数字明显大于辅比例，且辅比例弱化透明度（`opacity: 0.72`），形成清晰主次；涨跌配色沿用 `--color-rise` / `--color-fall` 语义变量，禁止页面硬编码颜色。
- props：
  - `value`：主金额（元）；`ratio` 为 null / undefined 时仅显示金额（如无总市值、市值为 0）。
  - `ratio`：辅比例（百分比数值，如 `3.21` 表示 `+3.21%`）；缺省时不渲染比例行。
  - `showSign`(默认 true)、`showCurrency`(默认 true)、`moneySize`(默认 `md`，即 16px 主数字)。
  - `ratioPrecision`(默认 2)、`ratioSuffix`(默认 `%`)、`showRatioSign`(默认 true)。
  - `ratioAutoColor`(默认 true，按正负涨跌着色；占比等非涨跌语义请传 `false`，比例走中性 `--color-info`)。
  - `alignRight`(默认 true，表格列右对齐)、`emptyText`(默认 `--`)。
- 调用示例（自选页持仓收益列，金额上 + 收益率下）：

  ```vue
  <MoneyWithRatio
    :value="holdingPnl"
    :ratio="holdingPnlPercent"
    :show-currency="false"
    :show-sign="true"
    :auto-color="true"
  />
  ```

- 注意：比例行尺寸固定 `sm`(13px)，**不要**用 `size` 把它调得比主数字大；非涨跌语义（如持仓市值占比）务必 `:ratio-auto-color="false"`，避免把占比误染成涨红。
- **只有双行布局，无内联模式**：#1281 曾为压行高加过 `inline`（金额与比例同行），实测并排两个数字主次不清、列内拥挤，已随组件移除；需要更高信息密度的页面应从行高与列宽层面解决，不要再引入内联。

### AssetTypeBadge · 资产 / 账本类型胶囊

- 用途：资产 / 账本类型标签（股票、基金、可转债等），统一账本配色 `getLedgerColor`，禁止页面自定类型色。
- props：`type`(账本类型 key)、`label`(可选覆盖文案)、`variant`(`light` 浅底胶囊 / `tag` el-tag)。

### ProductDisplay · 产品信息单元格

- 用途：表格「产品信息」列的统一样式（名称 + `# 代码` + 类型标签），与导入预览页保持一致，禁止各页面手写 `.product-cell` / `.type-tag-inline` 结构。
- props：`name`(产品名称)、`symbol`(资产代码)、`typeLabel`(类型中文标签)、`compact`(紧凑两行)、`subMeta`(组合类分层信息行)、`showCode`(是否渲染 `# 代码`)、`badge`(市场徽标，默认空=不渲染)；`name || symbol || "--"` 兜底展示。
- 注意：`typeLabel` 为**后端类型文案**（如 `row.type_label`），非账本类型 key；按账本类型配色请用 `AssetTypeBadge`。
- **紧凑模式（`compact: true`）**：面向自选这类密集表格，两行紧凑结构——第一行名称，第二行 `# 代码` + 类型 + `#meta` 插槽注入的附加信息（**标签文字 chips**：数据色底纹描边、中性文字，点击即编辑 / 「＋ 标签」入口，虚拟聚合行 id=null 时不渲染入口）。语义是「两行紧凑」而非「单行压扁」（#1281 实测单行式让名称只剩两三个字，已废弃）。行内容 42px（20 名称 + 2 gap + 20 元信息）。
- **列宽规范（统一三档，禁止各页再手写 min-width 200+）**：
  - `min-width: 160` — 标准持仓 / 流水表（inventory、ledgers 交易、portfolio 持仓）
  - `232px` — 含类型标签与标签文字 chips、列多需要呼吸感的表（watchlist 自选；该列为 left 冻结列，用 `width` 而非 `min-width`）
  - `min-width: 120` — 纯名称紧凑场景（TransactionList 交易流水，无代码标签）
- **截断与 hover 提示**：组件内 `product-name` 已单行截断（`overflow: hidden; text-overflow: ellipsis`），名称溢出时由组件自身的 `title` 展示全名。**不要在含两行单元格（紧凑模式）的列上使用 `show-overflow-tooltip`**——EP 会给单元格加 `white-space: nowrap`，把两行结构压回一行；该 tooltip 只适合真正的单行单元格。
- **对账中心卡片复用**：`reconcile-workbench` 内产品展示一律走 `ReconProductDisplay`（`components/ReconProductDisplay.vue`，内部转 `ProductDisplay compact`，处理缺代码 / 现金等特殊码，规则在 `utils/reconProduct.ts`），小卡片外壳统一走 `ReconCard`（`components/ReconCard.vue`）；禁止再手写产品名/代码结构与卡片背景边框。

### 市场徽标（`badge`）· 加不加由维护者按判据自评（源 CNB #1684 四轮）

`ProductDisplay` 的 `badge` 是**消歧工具**，不是「信息越全越好」。数值**唯一实现**
在 `frontend/src/utils/marketBadge.ts` 的 `marketBadgeOf`（组件不自己算，
`docs/spec/frontend-ui.md` §1.4 编码红线）。

**两条判据，同时成立才加**：

1. **这个列表真的会跨市场混排** —— 同一屏可能出现 A 股 / 港股 / 美股 / 场外基金；
2. **读者靠已有字段分辨不出来** —— 如 6 位裸码 `004369` 既可能是场外基金也可能撞深市股票段。

**口径（owner 2026-12-19 拍板只做 ① 交易所级）**：`沪 / 深 / 北 / 港 / 美` + `场外` + `指数`。
**不做板块级**（科创 / 创业板 / 北交…）—— 那必须按代码段推，会重新打开
`backend/app/core/venues.py`「不许靠代码形态猜市场」的口子（`004369` 被推成
`SZ004369` 是实测踩过的坑）。**「场内」不出徽标**（有前缀的已显示沪/深/北，
无前缀的场内标的是猜）。判不出 → 空串 → 不渲染，**宁可没有不要错标**。

**判定顺序**（写死在 `marketBadgeOf`）：已带的交易所前后缀（`SH600519` / `00700.HK` /
`US:AAPL`）> `market` 字段（`CN_A` **不**推向任何交易所）> 显式 `venue=OTC` >
`asset_type` 缺省（`index` → 指数、`fund`/`money_fund` → 场外）。

**已加徽标（跨市场混排，判据成立）**：

| 位置 | 文件 |
|---|---|
| 自选表产品列 | `views/asset/watchlist/columnRenderers.tsx` |
| 首页自选摘要表 | `components/WatchlistWidget/WatchlistWidgetTable.vue` |
| 交易流水资产列 | `components/TransactionTable/TransactionAssetCell.vue` |
| 账户详情持仓明细 | `views/asset/ledgers/components/LedgerDetailHoldingsPane.vue` |
| 全面盘点持仓表 | `views/asset/inventory/components/InvestmentPositionTable.vue` |
| 清仓周期（表 / 卡 / 月） | `views/asset/cleared-cycles/ClearedCyclesTable.vue` / `ClearedCycleCards.vue` / `ClearedCycleMonth.vue` |
| 资产全景分组明细 | `views/asset/panorama/components/DetailGroupList.vue` |
| 组合持仓 / 未归档持仓 | `views/asset/portfolio/portfolioDetail/PortfolioHoldingsCard.vue` / `PortfolioUnarchivedCard.vue` |
| 逐持仓股息率 | `views/asset/dividends/components/DividendHoldingTable.vue` |
| MCP 导入流水预览 | `views/asset/investment/mcp-import/components/FlowPreviewTable.vue` |
| 探市观察列表（桌面表 + 移动卡） | `views/explore/components/ExploreWatchlistTable.vue` / `ExploreWatchlistCards.vue` |
| 提醒中心（`identityOf.badge` 转调同一实现） | `views/asset/alert-center/alertCenterModel.ts` |

**刻意不加（单品类 / 单市场，加了是噪声）**：基金体检 `CheckupTable`、E 账户对账
`ReconcileTable`（全部是基金）、经理任职基金 `ManagerFundList`、投顾成分基金
`AdvisorHoldingsTable`、非投资资产表 `CategoryAssetTable` / `OtherInvestmentTable`、
基金持仓明细 `ProductHoldingSection`（穿透到股票、单一市场）。

**下次改动时自查**：加了徽标却没在上表登记（或登记了却没加）⇒ 以本表为准对齐；
新增单一品类的表**不要**顺手加——先回答上面两条判据。

### 组合类标的的识别信息呈现（投顾组合 / 基金经理，强制口径）

组合类标的（`asset_type` ∈ `portfolio` / `manager`）**没有对外有意义的交易代码**：投顾组合用平台原生码（且慢 `ZHxxxx`、天天基金 `tgCode`），基金经理用 `MGR_` 派生码；其中天天基金 `tgCode` 属平台私有标识。因此：

- **禁止在 UI 上展示组合类标的的编码**（表格产品列、搜索下拉、详情抽屉一律不展示）。识别信息由 **名称 + 品类 +（平台 / 主理人 / 所属公司）** 承担；股票 / ETF / 基金 / 指数等**保留** `# 代码`（代码是它们的对外识别信息，也是用户核对标的的依据）。
- 统一实现：`src/constants/advisorPlatform.ts`
  - `isCompositeAssetType(type)` — 组合类标的判定（大小写不敏感）
  - `getAdvisorPlatformLabel(platform)` — `QIEMAN` / `DANJUAN` / `QIANGUNGUN` / `TIANTIAN` / `YINGMI` → 且慢 / 蛋卷基金 / 中欧财富 / 天天基金 / 盈米（未知值原样兜底）
  - **禁止各处再复制一份平台中文映射**（#1171 枚举一致性教训）。
- 既有落地：自选表格产品列 `views/asset/watchlist/columnRenderers.tsx`（`showCode: !isCompositeAsset`）与 `components/ProductDisplay`（`showCode` prop）。
- **组件层兜底**（D213）：`components/ProductDisplay` 另用 `isManagerSymbol(symbol)` 判经理码，即使宿主漏传 `show-code`（默认 `true`）也不渲染代码段与复制按钮；新增渲染 `ProductDisplay` 的宿主仍应传 `shouldShowAssetCode(...)`（唯一判据 `src/utils/assetDisplay.ts`）。经理码判据 / 归一 / 路由构造唯一实现在 `src/utils/productIdentity.ts`（守卫 `scripts/guard_mgr_prefix.py`：生产代码除该文件与后端 3 个归一处外不得出现 `MGR_` 字面量）。
- 同一口径覆盖：对比选择弹窗候选次要行（经理只显公司，不显裸哈希）、导出文件名（`<姓名>-基金经理研究报告-<YYYYMMDD>.html`，不含内部编码）、同名身份裁决弹窗（候选标「候选 N」+ 公司 / 任职 / 官方 ID，不上屏 `mgr_code`）。**地址栏路由可含 `MGR_` / 裸 `mgr_code`**——那是内部标识与链接契约，不是展示位。

### 添加自选弹窗 · 搜索结果项（`components/QuickEntry/AddToWatchlistModal.vue`）

- **两行分层**：第一行「名称 + 品类胶囊」（`--bg-soft` 底、`--radius-pill`、11px），第二行「识别信息行」（12px、`--text-tertiary`）——投顾组合为 `平台 · 主理人`，基金经理为所属公司，其余品种为 `# 代码 · 场内外`。名称单行省略 + `title` 兜全名。
- **禁止**把「代码 / 名称 / 类型 / 市场」四项平铺一行（`justify-between`）：实测信息主次不清，且无市场实体的品种（组合 / 经理）会出现 `—` 占位噪音。
- **下拉浮层样式必须写在不带 `scoped` 的样式块里**（`el-select` 的 dropdown 被 teleport 到 body，scoped 与 `:deep()` 都命中不到），并用 `popper-class` 限定作用域。EP 默认 `.el-select-dropdown__item` 是 `height` / `line-height: 34px` 的单行容器，自绘多行内容会**贴顶显示（视觉上「文字没有上下居中」）**，须覆写为 `height: auto` + `line-height: normal` 才能让行内 flex 的 `align-items: center` 生效。
- 已选资产信息卡与搜索项同口径：组合类不出现「代码」行，展示 平台 / 主理人；其余展示 代码 / 市场 / 类型。缺失值整行过滤，不渲染 `—`。

## PageSkeleton · 页面骨架屏（强制复用）

- 用途：页面加载骨架屏，模拟真实页面结构（概览指标卡 / 图表卡 / 表格行），作为内容占位容器防布局偏移（CLS）。
- props：`cards`(概览卡数，默认 3)、`chartCols`(图表卡列数，默认 2)、`tableRows`(表格行数，默认 6)、`productCards`(产品卡网格数，默认 0，聚合页专用，匹配真实产品卡网格)。
- 实现铁律（业界最佳实践）：
  1. **结构一致**：形状 / 数量 / 宽度与真实内容布局高度一致（真实 DOM + 灰底圆角，非装饰条条）；
  2. **轻量化**：纯 CSS `linear-gradient` 流光（background-size 动画，GPU 合成，不占 JS 主线程），1.8s 慢速。**流光本体单一来源 `frontend/src/style/_skeleton.scss`**（`wave-bar` mixin + `skeleton-wave` keyframes + `prefers-reduced-motion` 降级），PageSkeleton 与 `views/asset/watchlist/WatchlistTableSkeleton.vue` 共用——扫光带颜色走 `--skeleton-wave` 令牌（亮 / 暗分主题定义，对比度实测见 `src/style/colors.css` 与 `dark.scss` 的令牌注释），**禁止组件内自写渐变或把扫光带改回 `--bg-hover`**（与底色仅 1.03:1，扫光不可见、观感等于静态遮罩）；
  3. **A11y**：根节点 `aria-hidden="true"`；
  4. **阈值控制（使用方负责）**：请求 ≤200ms 返回时跳过骨架屏避免闪屏——`loading` 开始后 `setTimeout(200ms)` 才置 `showSkeleton = true`，加载结束清除计时器并复位。统一实现见 `src/composables/useSkeletonThreshold.ts`（startSkeleton / settleSkeleton）。

阈值示例（`views/asset/ledgers/detail.vue` 经 `useLedgerDetail`；`views/product/detail.vue` 经 `useSkeletonThreshold`，新页面照后者接线）：

```html
<PageSkeleton v-if="loading && showSkeleton" :cards="3" :chart-cols="2" :table-rows="6" />
```

## AssetAllocationDonut · 资产配置环形图（强制复用）

- 用途：资产配置分布图的统一组件（环形 + 底部图例：分类名 + 占比），替代各页手写 pie option。
  **此前 `ledgers/index.vue` 与 `ledgers/detail.vue` 各写一套、图例风格不一致，统一收敛到本组件。**
- 基于 `useEchartsLifecycle`：自动 render / window resize / 卸载 dispose / keepAlive 重绘（传新 data 引用自动重绘）。
- props：`data`(`{ name, value }[]`)、`colorMap`(name → CSS 变量名，如 `{ 股票: "--invest-stock" }`)、`emptyText`(空态文案)、`showLegend`(默认 true)。
- 颜色红线：必须经 CSS 语义变量（`colorMap` 传变量名，组件内 `getCssVar` 读取）；不传或缺失回退 `--chart-01~08` 循环。
- 参考实现：`frontend/src/views/asset/ledgers/detail.vue`（`typeColorMap` + `allocationData`）。
- **机器化拦截**：`scripts/guard_no_duplicate_pie.py` 扫 `type: "pie"`，除本组件与下述白名单外一律 CI 变红。新增例外必须同时更新该脚本 `WHITELIST` 与本小节，否则这道拦截会退化成「谁熟谁加」的橡皮图章。
- **已登记的例外**（#2164）：`frontend/src/components/Aggregation/AggregationBreakdownDonut.vue`
  （#2664 前内联在 `AggregationHero.vue`，`#980` 瘦身时整块搬出、白名单随之迁移）。
  按判据它本该走表内嵌条（基金侧 `fund_type` 常 > 6 类），但 hero 是**横向概览锚点**、
  空间放不下表格；它把 echarts 原生图例换成「HTML top5 + 其他 N 类」折叠，属
  **信息分层**而非「重新实现一套资产分布」——「读全分类」的诉求由聚合页下方的
  表内嵌条承担。中期可半收编：series 换成本组件并 `:show-legend="false"`，
  自定义 HTML 图例保留。

## 多分类配置展示：用「表内嵌条」，不单独立图表组件

- 判据是**分类数量与分类名长度**，不是个人偏好：
  - **≤ 6 类** → `AssetAllocationDonut`（环形看整体构成，图例即清单）；
  - **7 类以上 / 分类名长且必须读全** → **表内嵌条**：一行一个分类，
    行内比例条 + 精确值 + 合计行（同一行同时给出「排名感」和「精确数」）。
- 为什么删掉了 #2097 新建的 `AssetAllocationBars`（2026-10-12，#2097 收尾）：
  - 后端 `industry_chart` 就是 `industries[0].items` 的投影（同一份截断后的
    items、同一顺序，只过滤 `ratio > 0`）——「图表 + 表格」并排渲染的是
    **同一批数字**，不是互补信息；
  - 条形图自带精确数值标签后，表格原有的「给精度」职责已被图表接管，
    而表没删 —— 同一份名单渲染两遍，窄屏（<lg）堆叠时尤其明显；
  - 图表 y 轴标签写死 96px（≈8 个汉字），证监会门类名最长 15 字必被截断
    （「电力、热力、燃气及水生产和供应业」→「电力、热力、燃…」），
    **唯一能读全名的区域反而是表格**。把条长降级为表格里的一列之后，
    名称列拿到剩余全部宽度，长名换行而不再截断；
  - 纯 CSS 画条即可：为一个静态十来行的列表起一个 echarts 实例不划算，
    表格语义对读屏与复制也更友好。
- **表内嵌条的口径纪律**（承接旧 `formatValue` 那条，换形态不换口径）：
  - 条长按**本区最大值**归一，**不按「各行之和」**：占比之和未必等于 100
    （未披露项不在列表里），按和归一会把 47.94% 画成半条，读成「占了一半」；
  - 占比缺失的行**不画条**，只显示「—」——「有占比但极小」与「无占比」
    必须能区分；极小值给 3px 兜底宽度，否则 0.67% 在 47.94% 的最大值下
    只有 1.4% 宽，屏上是一条看不见的线；
  - 颜色沿用 `--chart-01~08` 循环，不引入新色；**颜色不承担分类职责**
    （分类名就在同一行，长度才是唯一的比例通道）。
- 参考实现：`frontend/src/views/product/components/ProductIndustrySection.vue`（行业配置）。

## RankBarList · 排行条列表（强制复用）

- 用途：「一行一条 + 条 + 一个占比」的排行（持仓结构 Top N、穿透的行业分布 / 个股层）。
  单一来源 `frontend/src/components/RankBarList/index.vue`
  （2026-11-15 由 `PenetrationPanel/PenetrationBarList.vue` 上提）。
- **为什么上提**：同一个页面里两块 Top 榜各写一套 —— 穿透个股层用条列表、
  持仓结构 Top 5 手写 `<table>`，同一个问题两种长相；持仓结构那版还并排列了
  **两个同量纲的占比**（占组合 5.6% / 占股票 8.6%），实测读不出区别。
- 入参：`rows[{ key, name, sub?, title, width, value, alt? }]`。
  `width` / `value` 都是**父级算好的字符串**——分母口径属业务语义
  （穿透行业行以「已穿透」为分母、持仓结构以占组合为分母并按组内最大值归一），
  渲染器不猜。
- 右侧**只放一个百分比**（`value`）；要第二个口径就写进标题行或 ⓘ，不加列。
  金额这类精确值进 `title`（悬浮提示）或页面下方的持仓明细，不在行内并排。
- 条列表没有表头行：父级必须在标题行或 ⓘ 里写明这个百分比的分母是什么。

## 稠密表格：共享样式约定，不建共享组件（源 CNB #553）

- 先划边界：**`el-table` 是「业务表」的实现**（44px 行高、可排序、冻结列，
  见 `style/el-table.css`）；**`.detail-table` 是「阅读表」的样式约定**
  （13px 字号、dense 行高、无交互）。两者不互相替代，也不许混写。
- 为什么是约定不是组件：详情页 5 张表的数据形状完全不同
  （`{行业, 占比}` / `{排名, 股票, 占比, 持股, 市值}` / `{代码, 净值, 多窗口收益}`），
  共享组件只能退化成「只有边框和 padding 的壳」，还多一层 slot 模板噪声。
  **长得像的东西用 CSS 约定收，算得一样的才用组件收。**
- 单一来源：`frontend/src/style/_detail-table.scss`（与 `_detail-common.scss` 同族）。
  可用的类只有四组——`.detail-table` / `--fixed` / `__num` / `__product` / `__empty`：
  - 单元格 `padding` 一律 `var(--space-2)`（#553 拍板：为了多列挤出的 `6px` 作废——
    横 6px / 纵 8px 读起来不是「更紧凑」而是「没对齐」）；
  - 分隔线只有一种：`tbody tr + tr` 一条 1px `--border-subtle`。表头用 500 字重 + 弱色
    代替实线，表尾用一条上边线与数据分开；
  - 数字列对齐唯一走 `.detail-table__num`（右对齐 + `tabular-nums`）。
    **不许把 `tabular-nums` 加在整张表上**——中文没有等宽意义；
  - 横滚（容器 `overflow-x: auto`）是稠密表**唯一**的窄屏降级策略，
    不写「窄屏卡片化」（5 张表各一套卡片形态比现在更碎）。
- 守卫：`scripts/guard_detail_tables.py`（并入 `ci.yml` 的 `frontend` job）。
  三条判据：详情页 `<table>` 必须带 `detail-table`；不得手抄第二份表格基线
  （`width + border-collapse + padding` 三件套）；不得自写数字列 `text-align: right`。
  存量另有 5 处手抄基线按文件冻结（只减不增，收编前先判定该表语义）。
- 已知边界：`:class` 动态类名放行（静态判据看不见运行时类名，猜它会误报）；
  守卫不判视觉、不判列宽、不判该不该用表格。
- 落地：`ProductPositionSection` / `ProductIndustrySection` / `ProductHoldingSection` /
  `ProductEtfCompare` / `ProductIndexWeights`。

## TemperatureGaugeCard · 温度环形卡（三页复用）

- 供「探市 / 温度计 / 达报」使用，纯 SVG 圆环（与现有温度计页一致，不引入 echarts）。
- 标题默认「综合市场温度」，可转债温度等通过 `title` prop 覆盖（如 `title="可转债温度"`）。
- 颜色语义分两类，单一来源见 `src/style/colors.css` 的 `--temp-*` token，由 `scale` prop 选择：
  - **`scale="level"`（默认）· 综合市场温度**：取档位语义色 `<40 → --temp-low`，`40–60 → --temp-mid`，`>60 → --temp-high`。
  - **`scale="band"` · 其它温度（如可转债）**：按数值取温度带色，与档位阈值逐条对齐：`≤15 → --temp-cold`，`≤35 → --temp-cool`，`≤65 → --temp-neutral`，`≤85 → --temp-warm`，`>85 → --temp-hot`。保证颜色语义与数值区间严格对应，避免与涨跌红绿混淆。
  - 显式覆盖：`tone="low" | "mid" | "high"` 优先级最高，用于不必按数值推断的场合。
  - **现状（2026-09-16 核对）**：两个调用方（探市概览档 / 深度档）均为综合市场温度，走 `level` 三档；`band` 五档已实现（#1549 T3.4），供后续非综合温度环形使用。**阈值与取色表只允许有一份口径**：改本表须同步 `frontend/src/components/TemperatureGaugeCard/index.vue` 的 `BAND_THRESHOLDS` / `BAND_COLOR`。
- 档位文案：偏低·偏冷 / 正常·温和 / 偏高·偏热（由 `level` prop 透传，对应温度档位文案）。
- **职责单一**：本组件只渲染圆环与标题、caption，不再内嵌恐惧贪婪或短中长期。相关上下文由 `TemperatureContextCard` 承载。

## TemperatureContextCard · 温度上下文解读卡

- 承载从 `TemperatureGaugeCard` 拆出的文字信息：温度等级标签、恐惧贪婪指数、短 / 中 / 长期温度。
- 等级标签固定于标题行右侧，与 MetricCard 统一。
- 恐惧贪婪指数用「数值 + 分 + 情绪描述」三件套展示。
- 短中长期用胶囊行排列，每个胶囊包含色点、周期名、温度值。

## PageHeaderBar · 页面统一页头

| 元素 | 字号 | 字重 | 颜色 |
|------|------|------|------|
| 标题 | `var(--text-display)`（32px） | 300 | `--text-primary` |
| 副标题 | 14px | —— | `--text-secondary` |
| 更新时间胶囊 | 12px | —— | `--text-tertiary`，`--bg-soft` 底 + `--border-light` |

- props：`title` / `subtitle` / `updatedAt`；**可选具名插槽 `#action`**（右侧页面级操作槽，与更新时间胶囊同行、窄屏换行左对齐）。页面级操作（历史 / 新对话 / 新建）应放这里，而不是在页头下方另起一条工具栏——「页头 + 工具条」双层头部是 #1714 复核判定的主要违和来源，约定见 `frontend/design.md`「页头操作槽与『一层页头』原则」。

> 副标题风格：专业、客观，避免过度口语化。

**响应式（#1571 实测定稿）**

| 档位 | 布局 |
|------|------|
| ≥ `md`（768px） | 横排：左侧标题 + 副标题，右侧更新时间胶囊；横向内边距 `--space-standard`(24px) |
| < `md`（768px） | 纵排：标题 → 副标题 → 更新时间胶囊，文字块撑满整行；横向内边距收窄到 `--space-compact`(16px) |

- **文字块必须 `min-width: 0`**：flex 项默认 `min-width: auto`（不低于 min-content），
  不显式允许收缩时，标题块下限会和右侧 `nowrap` 的更新时间胶囊一起顶破容器——
  375 视口下副标题曾被挤到仅 129.8px 宽、折成 4 行。
- **不给副标题加截断 / tooltip**：纵排后副标题本就拿满整行，截断反而丢信息。
- 断点取值见 `frontend/design.md` §Viewport「断点单一来源」，勿在此另写 px。

## ChatWorkbench · 账本精灵工作台（`views/agent/`，2026-11 布局重构）

> 取代旧「页头 + 折叠历史卡 + 居中 hero + 贴底 chips dock」形态。改版动因是四条实测问题：最新回复落在视口外且不自动滚动、空态是营销海报且两处重复入口、消息列 820px 与满宽 dock 不等宽、历史栏用旧配色族（`--bg-muted` / `--border-light`）像浮起来的浅蓝方块。

### 布局（`index.vue`）

- **页高按视口算 `min-height`、页面自己滚**（2026-11 修正，勿改回钉死 `height`）：`min-height: calc(100dvh - 顶栏 - 页脚 - 横幅)`，内容多时交给外层 `el-scrollbar` 唯一那条滚动条；`.chat-list` 保持 `overflow: visible`，**输入 dock 用 `position: sticky; bottom: 0` 贴底**（底色 `--bg-surface` 必须不透明，消息会从下方穿过）。
- **左栏 `.agent-rail`**（232px，右侧 1px `--border-subtle`）：`新对话` 按钮 + `SessionHistory`。≥lg 才有，**用 `v-if`（`useMediaQuery("(min-width: 64rem)")`）而非 CSS 隐藏**——隐藏后组件仍会 mount 并白拉一次 `GET /api/agent/sessions/`。
- **左栏默认收/展随视口，不随记忆**（2026-12 `useAgentRail`）：<2xl（1536px）默认收起、≥2xl 默认展开；只有用户**显式点过**「会话记录」才落 localStorage 并从此以他的选择为准。为什么不记「最后一次」：视口会变（外接屏 / 分屏 / 拖窗口），把自适应结果写进存储会让从未表达偏好的用户在大屏换小屏后永远停在展开态。实测依据：1280/1366/1440 三档展开时对话列只剩 762 / 848 / 880px，导航吃掉了看数字的主区。
- **内容岛 = 左栏 + 列间距 + 对话列**：`.agent-body` 的 `max-width` 按 `232px + --space-6 + 880px + 2×页边距`（= 1188px）计算并居中，宽屏时三者作为一个整体，左栏紧邻对话列；对话列一超过 880px 就只长左右留白，不再出现「左栏贴最左、对话列在剩余空间里单独居中」的割裂。
- **收起态与宽屏档各换一组令牌**（2026-12，`_layout.scss`）：
  - `.agent-page--solo`（左栏收起）：对话列上限 880 → **1200px**，岛 1188 → 1248px。旧口径「岛恒 1188 + 列恒 880」在收起态是坑——rail 被摘掉后 `.chat-column` 仍在岛里按 880 居中，省下的 232px 变成两侧死区而非对话面积。
  - `.agent-page--wide`（≥2xl / 1536px，与 `contentWide` 同断点）：对话列 880 → **1400px**，岛 → 1448px，且页面自身 `max-width` 放开到 1448。根因是两级上限叠加——外层 `--layout-content-width: 1400px` 与本页 `--agent-col-w`，实测 1920 视口全屏只铺到 1200px（两侧各空 360）、2560 各空 680。上限仍留 1448 而非 `none`：`lay-content` 的 stretch 上限是 1440，写 none 只会让页头/页脚与内容列宽度不一致。
- **页头挂在对话列内**（`.chat-column > .agent-page__header`，横向内边距清零）：标题 / 副标题 / 页头操作与消息、输入区共用同一条左边缘。此前页头横跨「左栏 + 对话」两块，宽屏下标题与对话错开最多 300px。
- **对话列 `.chat-column`**：页头 + `.chat-list` + dock 同宽（上限随上面三档变），dock 的 `border-top` 因而只属于对话列。`.chat-list` 用 `flex: 1 0 auto` 吃掉剩余高度（dock 位置不随内容量漂移）；有对话时加 `.chat-list--filled`（`justify-content: flex-end`），一两轮消息紧邻输入区，空态能力目录仍从顶部开始。
- **<lg**：左栏不渲染；页头操作槽出现「历史 / 新对话」，历史走 `el-drawer`（标题「会话记录」），内容 `v-if` 只在打开时挂载。
- **滚动到底**：`scrollChat` 用末尾锚点 `bottomRef.scrollIntoView({ block: "end" })`，**不再**写 `el.scrollTop`——后者要求调用方确知哪一层才是滚动容器，改版前就是写给了 `overflow: visible` 的元素、赋值静默无效。

### 空态：能力目录（`AgentHero.vue`）

- 标题「想查什么，直接问」+ 一句能力与边界说明；**不再用品牌渐变口号**。
- 说明用**陈述句罗列**（「能查持仓、收益、交易流水和基金资料。只读账本，不改数据。不做涨跌预测，也不给买卖建议。」），三条边界一条不少。两次文案检查的教训连起来看：先去掉无主语条款（像后台备注），又去掉第一人称自述（「我只读你的账本，不改动一个数字」仍是「我问你答」的角色扮演腔，2026-12 用户判定 AI 感过强）。现在只留具体名词 + 短陈述句，不排比、不对仗、不造「温度/事实」这类抽象词。
- **能力清单来自后端单一真源**（2026-12 `#3743` 起）：`GET /api/agent/capabilities/`，由 `useCapabilities` 加载后作为 props 下发。前端不再维护任何能力名 / 问句（旧 `agentQuickActions.ts` 的 `AGENT_CAPABILITIES` 已删除），新增工具或 Skill 只要进注册表就自动出现在空态目录与抽屉里。`group_labels` 也由后端给（展示名按「用户要做什么」取，如「查我的账 / 查某只基金 / 看市场」，**group key 仍是 API 契约，不随展示名改**）。
- **三段式编排**：主入口整行大卡（account 组首个零参数能力，通常是资产总览）→ 常用 3 槽（按最近使用排序，`useRecentCapabilities` 记 localStorage）→ 「更多能力」默认折叠、按 group 分节。单卡结构与「点即问 / 就地填参」交互在 `AgentCapabilityCard.vue`。
- **需连接未连接的能力不隐藏**：卡片照常列出并标「需连接 <服务名>」，点击改为跳数据连接页（带 `?provider=`）。判据只在后端字段（`requires_connection` / `connected`），前端不猜哪个能力要授权——隐藏等于用户不知道有这能力，也就不会去连。
- **E2E 必须打桩**：能力目录既然是后端真源，而本仓 E2E 不带后端，`e2e/support/capabilities.ts` 提供最小清单桩（1 主入口 + 3 常用 + 6 更多、两个分组）。桩里的项数参与「更多能力（N 项）」断言，改桩就要同步断言。
- 每项 = 图标 + 能力名（`--text-small` 600）+ 一句「能查到什么」（`--text-label` `--text-tertiary`），整块是 `button`（键盘可达、`--focus-ring`），点击即发问；`≥sm` 两列、`<sm` 单列。
- **只列后端工具已支撑的能力**：新增条目必须先在工具注册表里有对应工具，否则是承诺没兑现的空入口。示范问句还须过 `intent_guard`：用**数据查询**句式（「按什么行业」），不要用「这只基金怎么样」——后者命中 B3 建议规则，点了必被拒。

### 消息（`AgentMessageItem.vue`）

| 角色 | 形态 | 底色 / 文字 |
|------|------|------|
| 用户 | 右对齐气泡，≤78%（`<md` 88%），尾角收小 `--radius-sm` | `--brand-solid` / `--text-inverse` |
| 助手 | **无框答案块**，占满消息列，正文 1.75 行高 | 透明 / `--text-primary` |
| 服务提示 | 左对齐气泡 | `--bg-soft` / `--text-primary`，描边 `--color-danger` |
| 等待态 | 胶囊一行「分析中」+ CSS 省略号（`steps` 关键帧，不用 Emoji） | `--bg-soft` / `--text-tertiary` |

- **助手不再套气泡**：旧版把结构化回答塞进气泡 78% 宽度里，表格挤成豆腐块。现在表格拿到整列宽度。
- **角色徽标**：助手 / 服务提示 / 等待态上方一行 20px 圆形徽标（助手 `--brand-100` 底 `--brand-700` 图标 `MagicStick`；服务提示 `--color-danger-10` 底 `--color-danger-ink` 图标 `WarningFilled`）+ `--text-label` 角色名；用户侧不显示。
- **结构化表格**：自带卡片（`--bg-card` + `--border-subtle` + `--radius-md`），横向可滚，首末列去左右内边距贴边，`tabular-nums`；行级 `kind='pnl'` 列染 `--color-rise-ink` / `--color-fall-ink`（涨红跌绿）。
- **指标 chips（result 态）**：仅当 `data` 为扁平标量记录时渲染；`--bg-subtle` 底 + `--border-subtle` + `--radius-pill`，key `--text-tertiary`、value `--text-primary` 500 字重 + `tabular-nums`。**不给指标染涨跌色**——汇总值不是涨跌语义。
- 模型输出渲染前剔除 Emoji：全站禁 Emoji 只有约定没有 lint 兜底，页面内就是那道兜底。

### 输入 dock（`AgentComposer.vue`）

- 只保留**胶囊输入**（`--radius-pill` 容器 + `--border-default`，`focus-within` 走 `--focus-ring`，内层 textarea 去边框透明）+ **44px 圆形发送/停止复合按钮**（`ArrowUp` → 12px 方块，`aria-label` 随态切换）。
- **思考档位选择器 / 输入胶囊 / 发送按钮同高 44px**（`--composer-h`，2026-12）：原先是 24 / 41 / 44px，底边对齐而顶边参差，整行像三个控件硬拼；档位选择器需同时覆盖 `.el-select__wrapper` 的 `min-height`。
- **不再放能力 chips**：与空态目录重复（空态 8 项、chips 3 项，同一批入口渲染两遍）。快捷键说明留在 placeholder「Enter 发送，Shift+Enter 换行」。
- **状态文案只在思考中 / 刚被停止时出现**；空闲返回空串、不渲染那一行（旧版常驻「回车发送 · 信息不全会先确认」是噪音）。

## ChatBubble · 对话气泡（历史约定，语义仍适用）

三态渲染：`clarify` / `result` → 助手；`error` 与网络层错误 → 服务提示；用户消息右对齐。全部走语义令牌，暗色自动生效（`design.dark.md` 无额外规则）。

| 角色 | 底色 | 文字 | 描边 |
|------|------|------|------|
| 用户（右侧） | `--brand-solid` | `--text-inverse` | 透明 |
| 服务提示（左侧） | `--bg-soft` | `--text-primary`（角色标签 `--color-danger`） | `--color-danger` 1px |
| 等待态 | `--bg-soft` | `--text-tertiary` + CSS 动画省略号 | 同服务提示 |

- 气泡形态：`--radius-lg` + 尾角收小（用户右下 `--radius-sm`）；内边距 `--space-3` × `--space-compact`；`white-space: pre-wrap`。
- 助手消息自 2026-11 起是**无框答案块**（见上节），不再使用气泡形态。
- 空态 / 输入区的示例问句**单源**：已随 `#3743` 移到后端（`deriveAsk` 按 `label` + `arg_mode` 派生，见 `capabilityModel.ts`），前端不再持有问句文案。

## PageFooter / MarketFooter · 探市 / 温度计页脚（复用）

- 结构：左侧「复盘」引导 + 右侧公众号引导卡片。
- **背景同色收尾**：页脚容器与各区块卡背景一致，使用页面底色 `--bg-page`（不再用卡片底 `--bg-soft`），避免页脚在页面底部出现色块割裂。
- **公众号引导**：右侧卡片内含二维码占位块（`.footer-card__qr`，96×96，虚线边框 + `QR` 字样占位），文案改为「扫码获取更多市场温度解读」。上线时替换为真实二维码图片。
- **禁止复制粘贴串味**：
  - `revisitText`（复盘首句）和 `revisitItems`（复盘列表）都必须与页面语义一致。
  - 温度计页可用「体温」「市场温度解读」等表达；探市页不得出现此类专属词汇。
- `revisitText` / `revisitItems` 使用专业、克制的表达，避免鸡汤式文案。

## AppFooter · 全站统一页脚（布局级）

- 三栏：品牌 / 导航 / 公众号 + 底部风险免责声明 + 版权。
- 接入 `layout/index.vue`，登录 / 注册页通过 `route.meta.hiddenFooter` 隐藏。
- 免责声明固定文案：「市场有风险，投资需谨慎。本平台内容仅供参考，不构成任何投资建议。」

## 导入预览问题摘要三卡片（#1791，导入向导页面级形态）

> 位置：`src/views/asset/investment/import/components/SummaryPanel.vue`（第 3 步「预览与修正」，表格上方常驻）。源设计 #783 §3 原型。**三卡片是数据分诊的唯一分类法**，已吞并并删除原 `SummaryStats.vue` 胶囊 Tab（全部 / 已校验 / 重复项 / 待确认），禁止两套口径并存。

- **结构**（自上而下）：
  1. 标题：`数据预览 — 系统已自动分析`；存在疑似重复或需修正时追加 `，发现以下问题`。
  2. 三卡片（grid `repeat(auto-fit, minmax(240px, 1fr))`，图标用 Iconify `ep:*`、**禁 emoji**）：

     | 卡 | 图标 / 语义色 | 附加内容 |
     |----|----------------|----------|
     | 数据完整 `complete` | `ep:circle-check-filled` / `--color-success-ink` | 三态全选复选框 +【展开查看】 |
     | 疑似重复 `duplicate` | `ep:warning-filled` / `--color-warning-ink` | 复选框 + 说明「已自动跳过，如需保留请手动勾选」+【展开查看】 |
     | 需要修正 `fix` | `ep:circle-close-filled` / `--color-danger-ink` | 细分错误 chips（解析错误 / 代码未匹配 / 数量或价格缺失 / 数据不一致）+【批量修正】+【展开查看】 |

  3. 底部行：`已选择 N 条` +【展开全部数据（总条数）】。
- **和式不变量（硬规则）**：`complete / duplicate / fix` 互斥完备（谓词 `categorizeRow`，`useImportWizard.ts`），卡片计数、fix 细分 chips、表格状态过滤**共用同一谓词**——「卡片条数 = 展开后表格条数 = 底部总条数」是结构性成立，不是各数一遍再对数；**禁止**再引入并行分类口径。
- **卡即过滤器**：【展开查看】把 `tableStatusFilter` 置为该卡键、再点【收起】复位；展开时同时清掉子分类与「只看问题」开关（叠加会破坏上面的等式），关键词 / 类型搜索保留（正交收窄）。
- **常驻不滚动**：面板位于 `.step3-body`（flex 列 + `overflow: hidden`）内且 `flex-shrink: 0`，表格 `.step3-right` 是唯一滚动容器——展开任一类别时摘要面板不得消失。
- **复选框作用域**：卡片全选只作用于该类「可勾行」（解析错误 / 数量价格缺失 / 资金划转 / 已忽略行不可勾；**疑似重复行可勾**，#1791 验收④——后端落库边界见该 issue 评论）。
- **令牌**：面板 `--bg-card`、卡片 `--bg-subtle`、边框 `--border-default`、圆角 `--radius-sm`；细分 chip `--color-danger-10` 底 + `--color-danger-30` 边 + **`--color-danger-ink` 字**（文字级必须 `-ink`，直接用 `--color-danger` 暗色仅 3.36:1）。无硬编码 hex，暗色自动适配（见 `design.dark.md` 注记）。

## 批量修正面板（#1792，导入向导页面级形态）

> 位置：`src/views/asset/investment/import/components/BatchFixPanel.vue`，由 `PreviewStep.vue` 在摘要面板下方**内联展开**（`v-if="showFixPanel"`，布局 class `.step3-fixpanel`）。源设计 #783 §4~§5。摘要、内联面板、表格同屏不覆盖是验收硬项（`rg -e 'el-drawer' …/PreviewStep.vue` 须 0 命中）。**#3643 后续 修订**：逐条卡片表单（`single` 形态）从 180px 内联面板挪进 `BatchFixDrawer.vue`（右侧 560px 抽屉，`[data-fix-drawer]`），内联面板只留分类批量分区与【打开逐条修正】入口；摘要 / 面板 / 表格仍同屏，抽屉只在逐条填写时覆盖。

- **结构**（自上而下）：
  1. 顶部动作行：形态标签（`[data-fix-mode]`，文案「分类批量修正模式 / 逐条修正模式 / 请到完整表格处理」）+【自动修复可处理项】+【撤销上一步】（`canUndo` 控制禁用）。
  2. 错误提示条（`batch` 形态含解析错误时，§4-4）：「另有 N 条解析错误不支持批量修正」+【跳过这 N 条】+【去完整表格】；`table` 形态另有同构提示条（含【跳过】【去完整表格】）。
  3. 四分区 grid（`repeat(auto-fit, minmax(300px, 1fr))`；分区头点击 = 过滤表格，动作区 `@click.stop` 不冒泡）：

     | 分区 | `data-section` | 动作 |
     |------|----------------|------|
     | 代码未匹配 | `missingCode` | 【匹配基金代码（基金行数多于一只时显示）】+ 代码输入 +【应用到全部】+【全部跳过】 |
     | 单价/数量缺失 | `missingQtyPrice` | 「可自动填充 N 条」+【自动填充】【查看已填充数据】【撤销】【逐条修正】【全部跳过】 |
     | 数据不一致 | `mismatch` | 【自动修正金额】【逐条修正】【全部跳过】 |
     | 逆回购识别（信息型） | `reverse_repo` | 【查看转换结果】(el-dialog：识别依据 + 配置目标) /【撤销】（liquid→longterm，`repoRevertable` 为空即禁用） |

  4. `single` 形态：内联面板保留标题行（范围 + 条数）+【返回分类批量】（`fixModeOverride === 'single'` 时）+【打开逐条修正】；卡片式单条表单（`[data-fix-card]`，按分区渲染对应表单 +【应用】/【重算金额】+【跳过】）在右侧抽屉 `BatchFixDrawer.vue`（560px，`[data-fix-drawer]`）内渲染，进入 `single` 形态自动展开、关闭后可由入口按钮再开；字段纵向排布（标签在上、输入框 100% 宽，数量/单价两列 `minmax(0,1fr)`），修正原先输入框被压到 132px 不可用的问题。
  5. 底部【收起批量修正】+ 两个 `el-dialog`（已填充数据 / 逆回购转换结果）；收起面板同时关闭逐条抽屉。
- **补码抽屉与别名记忆（#3643 后续）**：`FundMatchDrawer` 点选候选先同步落「已应用 N 条」成功态（乐观更新），整表重算推到下一事件循环；本次确认的「名称 → 代码」同时 fire-and-forget `POST /api/importers/aliases/`（失败不阻塞本次补码），下次解析由名称记忆自动匹配（行列 `alias_matched`，三处 UI 统一成功色 `--color-success-ink` / `--color-success-20`：「自动匹配」tag、「已自动匹配 N 行」汇总、候选「曾自动匹配」chip）。
- **形态判定**：纯函数 `classifyFixMode`（`composables/batchFixLogic.ts`）——无问题 `none` / 单一可批量分区固定 `batch` / >10 `batch` / ≤10 混合 `single` / ≤10 纯错误 `table`；与撤销快照 `snapshotRows / restoreRows` 同受 vitest 单测覆盖（`pnpm test:unit`）。
- **撤销栈**：`fixUndoStack` 上限 20 层；分区【撤销】按 `undoTopScope` 与本分区作用域匹配才可点，顶部【撤销上一步】逐层回滚；`autoFix` 组合操作合成为单条入栈。
- **令牌**：面板 `--bg-card`、分区 / 卡片 `--bg-subtle`、边框 `--border-default`、圆角 8px；计数警示 `--color-warning-ink`、错误 `--color-danger-ink`、形态标签 `--text-secondary`。无硬编码 hex（暗色见 `design.dark.md` 注记）。

## 行内就地编辑（#1790，导入预览表格三列）

> 位置：`src/views/asset/investment/import/components/EditableCell.vue`（数量 / 单价 / 金额三列通用），编辑状态由 `composables/useImportWizard.ts` 驱动，纯逻辑在 `composables/cellEditLogic.ts`（vitest 单测钉住）。源设计 #783 §6.2「编辑就地转为输入框」——**禁止改回 `el-popover` 浮层**（`rg -e 'el-popover'` 于 `import/` 目录须 0 命中，E2E 另断言页面 `.el-popover` 为 0）。

- **进入**：**单击** / Enter / Space 点击展示态即就地进入编辑并自动聚焦（§6.2 原文为「点击」；#1790 正文写「双击」系误引，已在 issue 评论留痕）。同一时刻仅单行单格处于编辑态（`editingRowKey`）：跨行切格走 `saveAllEditingRows + closeAllEditing`，同行切格由 `startEdit` 兜底按提交收尾上一格，已改值不丢。
- **键盘**（展示态与输入框焦点均绑定；页面有 `.edit-hint` 交互说明，见 TableControls）：
  - `Enter` = 提交并**停留当前格**（焦点回展示态，可再按 Enter 继续编辑）；
  - `Esc` = 取消还原（`_oldValue` 还原，与弹层时代【取消】语义一致）；
  - `Tab` = 提交并跳**下一可编辑格**（DOM 顺序即列序：数量→单价→金额→下一行……；末格提交并停留）。
- **金额自动重算**（#783 §6.2；纯函数 `cellEditLogic.recalcAfterEdit`）：改数量 / 单价 → `金额 = 数量 × 单价`（2 位）；改金额 → 有数量则反算单价（4 位）、数量缺失但单价在则反推数量，**两者均缺失不计算**（§6.2 明文）；编辑字段自身为空时仍走 `smartFill` 互推。重算后的金额与数量×单价恒等，只会消解「数据不一致」、不会制造新不符。
- **草稿与还原**：输入框绑定本地 `draft`（`-` / `abc` 这类非纯数字中间态只留草稿、不污染行值与分类判定），行值随输入实时写回，保证 `saveAllEditingRows` / 点击切格兜底不丢改动；Esc 统一由 `finishEdit` 从 `_oldValue` 还原。
- **列收敛**：数据列 9 + 勾选 50 + 操作 120 = **11 列**（§6.1），数据列一律 `minWidth`（design.md「冻结列与横向滚动规范」第 4 条：仅冻结列用固定 `width`）；手续费（两模式）/ 合同编号 / 发生金额（股票模式）列**退场但数据仍完整携带**（导入载荷不受影响，仅不再占列）；`cell-missing` 高亮由手续费列改挂**金额列**。
- **补全入口**：操作列【补全】（缺数量 / 价格时）直接就地打开对应格；`missingField` 基金模式仍返回 `null`（该捷径暂不提供，修正走批量面板）。
- **令牌**：`.edit-hint` 提示 `--text-tertiary-ink`；展示态悬停 `--el-color-primary`。无硬编码 hex（暗色自动适配）。

## 共享基建（composables / utils 层，强制复用）

> 本层为**非 UI 的共享逻辑**（图表生命周期 / 图表取色 / 币种换算），与页面级 UI 组件同属「强制复用」范围。
> 各页面**禁止**重新手写 `echarts.init` + `getComputedStyle` 读色 + `window.addEventListener("resize")` + `onBeforeUnmount dispose` 这类逻辑，统一收口到以下入口。

| 基建 | 路径 | 职责 |
|------|------|------|
| `useEchartsLifecycle` | `src/composables/echarts/useEchartsLifecycle.ts` | 统一 ECharts 生命周期：render / resize / 卸载 dispose / keepAlive 重绘 |
| `getCssVar` / `CHART_TOKENS` / `getChartPalette` | `src/composables/echarts/theme.ts` | 图表读色唯一入口（读 CSS 语义变量，禁止硬编码 hex） |
| 汇率 / 币种常量 | `src/constants/exchangeRates.ts` | 币种 / 汇率 / 符号单一来源（实时汇率以后端 CNY 下发为准，本文件仅前端兜底） |
| 货币工具 | `src/utils/currency.ts` | `toBaseCurrency` / `fromBaseCurrency` / `getCurrencySymbol` / `formatAmount` |
| `usePageRefresh` | `src/composables/usePageRefresh.ts` | 全局刷新事件订阅（防抖计时器每实例私有） |
| `useFundTradeDate` | `src/composables/useFundTradeDate.ts` | 基金交易日期联动（calcFundConfirmDate + fetchFundNav），BuyForm / SellForm / TransactionEditDialog 三处共用 |
| `usePositionValuation` | `src/composables/usePositionValuation.ts` | 持仓盈亏双线接线（已确认 `confirmedPnl` + 预估 `estimatedPnl` / `estimateHint`），#1104 |

### useEchartsLifecycle · 图表生命周期

- 用途：取代各页手写 `echarts.init` / `window resize` 监听 / `onBeforeUnmount dispose`，统一收口，杜绝内存泄漏与 keepAlive 缓存页图表空白。
- 入参：
  - `specs: ChartSpec[]`，每个 `{ ref: 容器模板 ref, build: (el) => EChartsInstance }`；`build` 内部 `echarts.init(el)` + `setOption` 后返回实例。
  - `options: { keepAlive?: boolean; autoRenderOnMount?: boolean }`。
- 返回：`{ render, resize, charts }`。
- 用法：
  - 异步数据页设 `autoRenderOnMount: false`，数据就绪后调 `render()`；同步数据（渲染时即有数据）可省略，挂载后自动渲染。
  - keepAlive 页务必传 `keepAlive: true`（`onActivated` 自动 resize，修复缓存回来图表空白 / 尺寸错乱）。
  - `render()` 每次先 dispose 旧实例再重建，重复调用安全（无重复 init 警告）。

  ```ts
  import { ref } from "vue";
  import echarts from "@/plugins/echarts";
  import { useEchartsLifecycle } from "@/composables/echarts/useEchartsLifecycle";

  const pieRef = ref<HTMLElement | null>(null);
  const { render } = useEchartsLifecycle(
    [
      {
        ref: pieRef,
        build: (el) => {
          const c = echarts.init(el);
          c.setOption({ series: [{ type: "pie", data: [] }] });
          return c;
        }
      }
    ],
    { keepAlive: true, autoRenderOnMount: false }
  );
  // 异步数据就绪后：render();
  ```

### theme.ts · 图表取色

- 图表颜色一律 `getCssVar(CHART_TOKENS.rise)` / `getChartPalette()`，**禁止硬编码 hex**（design.md「Data Visualization」红线）。
- `getCssVar(name, fallback?)`：读取 CSS 语义变量（含前导 `--`），带 fallback（SSR 安全，`window` 不存在时返回 fallback）。
- `CHART_TOKENS`：集中维护图表常用语义色 token（`rise` / `fall` / `brand700` / `info` / `neutral` / `warning` / `success` / `accent` / 各级文字 / 边框 / 卡片底）。
- `getChartPalette()`：实时读取 `--chart-01`~`--chart-08` 8 色分类配色板（函数式调用，避免模块加载时主题未就绪读到空值）。
- 暗色模式由 CSS 变量自动切换，图表代码不判断主题。

### exchangeRates / currency · 币种换算

- 生产环境实时汇率由后端 enrich 计算并以 CNY 下发（`distributions.total_assets_cny` / `positions_total_mv`），前端一般无需自行换算；本组文件作为「前端按币种展示 / 换算时的唯一来源」，避免各页内联魔法数字。
- `constants/exchangeRates.ts`：`CurrencyCode`（CNY / USD / HKD / JPY）、`BASE_CURRENCY`、`EXCHANGE_RATES`（1 外币 = ? CNY，静态参考值）、`CURRENCY_SYMBOLS`。接入实时汇率时只改此文件，调用方不变。
- `utils/currency.ts`：`toBaseCurrency(amount, currency)` / `fromBaseCurrency` / `getCurrencySymbol` / `formatAmount(value, precision)`。
  - `formatAmount` 仅用于图表 tooltip / label 等**非 DOM** 字符串场景；DOM 着色展示仍用 `MoneyDisplay` / `MoneyWithRatio`。

### usePageRefresh · 刷新事件订阅

- 订阅全局 `refresh-ledger-data` 事件（`src/utils/mitt.ts` emitter），带防抖，卸载自动清理。
- 2026-08-15 修复：防抖 `timeoutId` 由模块级改为**每实例私有**。此前多个页面同时订阅时会互相 `clearTimeout` 对方定时器，导致先触发的回调永不执行。

### useFundTradeDate · 基金交易日期联动（强制复用）

- 用途：统一封装「交易日期 → `calcFundConfirmDate` → 确认日期 + 实际净值日 → `fetchFundNav`」调用链。**BuyForm / SellForm / TransactionEditDialog 三处共用**，此前各自重复实现同一套 `calcFundConfirmDate` 调用 + 响应解析 + `fetchFundNav` 拉取，现已收敛到本 composable。
- 路径：`src/composables/useFundTradeDate.ts`。
- 返回：`{ navLoading, actualNavDate, confirmDate, calcConfirmAndNav, reset }`。
- `calcConfirmAndNav(options)` 入参：
  - `tradeDate`（必填）：交易日期 `YYYY-MM-DD`。
  - `symbol`（可选）：基金代码。传入则自动用 `actualNavDate` 拉净值，返回 `nav` 字段。
  - `isAfter15`（可选，默认 `false`）：是否 15:00 后下单（影响确认日计算）。
- 返回 `CalcResult | null`：`{ actualNavDate, confirmDate, nav? }`。
- **调用方自行判断是否基金**（非基金不要调本 composable，股票/可转债确认日 = 交易日）。
- 用法示例：

  ```ts
  import { useFundTradeDate } from '@/composables/useFundTradeDate';

  const { navLoading, confirmDate, calcConfirmAndNav, reset: resetTradeDate } =
    useFundTradeDate();

  // watch 交易日期变化
  watch([() => form.value.trade_date, () => isAfter15.value], async ([newDate]) => {
    if (!newDate || !isFund.value) return;
    const result = await calcConfirmAndNav({
      tradeDate: newDate,
      symbol: form.value.symbol, // 传入则自动拉净值
      isAfter15: isAfter15.value,
    });
    if (result) {
      form.value.confirm_date = result.confirmDate;
      if (result.nav != null) form.value.price = result.nav;
    }
  });
  ```

- 已接入组件：
  - `QuickEntry/BuyForm.vue` — 传 `symbol`，自动回填净值到 `form.price`。
  - `QuickEntry/SellForm.vue` — 不传 `symbol`，仅算确认日用于展示 + 估算赎回费。
  - `components/TransactionTable/TransactionEditDialog.vue` — 传 `symbol`，自动回填净值 + 确认日。
- **禁止**在上述组件或新增的交易录入页面中重新手写 `calcFundConfirmDate` + `fetchFundNav` 调用链，统一走本 composable。

## 文案基调（页面级落地示例）

页面文案应保持**专业、客观、克制**，优先使用金融术语与结构化表达，避免过度口语化、场景化或鸡汤式表达。

| 场景 | 推荐表达 | 避免表达 |
|------|----------|----------|
| 指标说明 | 权益资产相对固收资产的预期收益优势 | 股票相对债券的便宜程度 |
| 指标说明 | 全市场当日成交金额，反映资金活跃度 | 全市场每日成交总量 |
| 页头副标题 | 聚合多源市场数据，构建全景估值与情绪监测体系 | 把全市场摊开来看哪里冷清哪里火热 |
| 复盘引导 | 建议结合估值、情绪与资金面综合判断，避免单一指标驱动交易决策 | 投资是场马拉松，不是百米冲刺 |
