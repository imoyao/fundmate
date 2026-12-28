/**
 * watchlist 自选表格列定义（columnDefs，数据驱动）
 *
 * 对应 issue #995（umbrella #1022）。
 * 把 index.vue 中 21 个硬编码 <el-table-column> 抽象为可配置的数据结构，
 * 模板改为 v-for 渲染。新增字段只改本文件 + renderer 注册表，不碰大组件。
 *
 * 实时数据继续走 useRealtimeQuotes（getValuationItem），renderer 内部
 * 内聚「实时覆盖静态」的双分支逻辑（见 columnRenderers.tsx），
 * 不在模板里散落 v-if realtimeEnabled。
 *
 * 约束（AGENTS.md）：不得在本文件/renderer 内新开 JSONP 通道；
 * 新实时字段一律经实时数据链路 renderer 消费。
 *
 * ── 实施状态（维护者须知）──
 * MVP 步骤 1（本文件 + columnRenderers.tsx 落地）、步骤 2（index.vue 数据列
 * 接入 v-for）与步骤 3（删除硬编码列、product/actions 切 renderer）
 * 均已完成：index.vue 已切换到全量 columnDefs 驱动，仅 selection 列因
 * type="selection" 无法 renderer 化而保留模板。后续字段扩展（#990/#992/#993）
 * 均在此 columnDefs 上增量开发，不应再向 index.vue 硬编码堆列。
 *
 * ── 2026-09-04 密度优化（#1281 第四轮）──
 * 原独立 marker 列（44px，置顶/关注状态图标）已删除：状态标记改为内联到
 * product 列名称前（常驻可见、点击即切换，见 columnRenderers.tsx renderProduct），
 * 置顶行另由 index.vue 的 :row-class-name 加底色区分；本表因此净释放约 44px
 * 横向空间（原独立 marker 列 44px 已并入 product 列内联，actions 列宽保持 110）。
 *
 * ── 2026-09-11 列宽表达方式与混合视图列集修订（#1421 / #1422 / #1425）──
 * 1) **列宽一律用 `minWidth` 表达**（固定列 product/_actions/selection 例外，仍用
 *    `width`）。原因：EP 的 `updateColumnsWidth()` 只把「不带数字 width」的列纳入
 *    余量分配（flexColumns），全列固定宽会让表格实体宽度恒等于 Σ列宽，容器再宽也
 *    铺不满，右侧留大片空白。改用 minWidth 后：容器有余量 → 按 minWidth 比例拉伸
 *    铺满；容器不足 → 各列回到 minWidth 并在**表格内部**横向滚动。
 * 2) **混合视图通用列集（顺序即默认展示顺序，2026-10-30 重排、2026-11-05 拆列）=
 *    名称 / 今日估算 / 昨日盈亏 / 最新价 / 走势 / 持有数量 / 持仓市值 / 持仓收益 /
 *    操作 = 1088px**：
 *    （2026-11-02 操作列由 140 收敛到 88——2 常驻按钮 + ··· 菜单，见 `_actions` 定义，
 *     总宽 1036 → 984；2026-11-05「当日盈亏」拆成「今日估算 / 昨日盈亏」两列常驻，
 *     新增 104px → 984 → 1088，见铁律 1。）
 *    即「对所有品类都成立」+「对所有可交易品类都成立」的列。真品类专属列
 *    （bond_* / index_* / fund_max_drawdown / links / advisor_* / return_*）留品类视图；
 *    添加自选日（#2640 起）/ 添加后涨幅 / 成本价 仍为「品类视图 + 列设置可选」。
 *    走势（`trend`）自 2026-10-26 起**恢复默认显示**（owner 拍板：持仓里必然要关注
 *    持仓产品的走势，不能省）；「今日涨跌幅」列已于 #2641 并入 #2640 的「当日盈亏」，
 *    后者在 2026-11-05 拆成两列（口径见 `dayPnl.ts`）。
 *
 *    列序口径（2026-10-30 owner 反馈「当日盈亏默认排得太后」）：**越靠左＝今天越需要知道**——
 *    今日估算 → 昨日盈亏 → 价格 → 走势 → 持仓规模（数量/市值/收益）。拆列后两列盈亏
 *    必须**相邻并排**，一个今天一个昨天才分得清（owner 2026-11-05 明确要求）。
 *    改序只动本数组顺序，用户的拖拽自定义顺序优先级更高（`columnOrder.ts` 重建，
 *    注意「部分顺序不能当全量用」，那是表头整段重复列的老 bug）。
 *
 * ── 表格宽度铁律（#1285 立，2026-09-11 #1425 重申，2026-10-26 / 2026-11-05 修订：
 *    改本文件前先读完）──
 * 1. **默认可见列总宽 ≤ 1088px**（现行，2026-11-05 拆列后实测即 1088、余量用满）：
 *    1040 是按最受约束的 1366×768 推出的「不横滚」值；2026-10-26 曾为留住走势列
 *    放宽到 1132 并接受表格内部横滚。#2641 删「今日涨跌幅」列 + 2026-11-02 操作列
 *    收敛后实测回到 984。**2026-11-05 owner 拍板：「今日估算 / 昨日盈亏」两列都必须
 *    默认可见（一个今天、一个昨天，一眼分得清），接受 1366 屏表格内部横向滚动**；
 *    新增 `yesterday_pnl` 104px 且**不**按「进一出一」减列，预算 984 → 1088。
 *    历史数字（1040 / 1132 / 984）只叙述沿革，**不再作为判据**；判据唯一出口是
 *    `__tests__/columnBudget.spec.ts` 的 `BUDGET = 1088`。要再加默认列，必须说明宽度
 *    来源并同步改本值 + 该 `BUDGET`，不允许无登记加宽。
 *    两端冻结列（product / _actions）常驻，「这是哪只标的 / 能对它做什么」始终可见。
 * 2. **横向滚动只能发生在表格内部**：`.el-table` 的外框宽 = 容器宽，列总宽超出时由
 *    Element Plus 在表格内部滚动；**页面级横向滚动条禁止**（#1341 的 flex min-width:0
 *    链就是这条的实现，改布局层时别把它拿掉）。
 * 3. **左右两端必须冻结**：`product`（fixed left）与 `_actions`（fixed right）恒定不滚动，
 *    用户滚中间列时始终能看到「这是哪只标的」与「能对它做什么」。
 *    → 三条必须同时满足。这是同一个问题的三次回归（#1285 → #1341 → #1425）：
 *      只满足其一（例如「为了铺满而不守预算」）会立刻退回「整表溢出」状态。
 */

import type { WatchlistItem } from "@/api/watchlist";

export type WatchlistRow = WatchlistItem;

/** 单元格渲染器类型，对应 columnRenderers.tsx 中的注册表 */
export type ColumnRenderer =
  | "product" // 代码/名称 + 标签 chips（ProductDisplay + TagChips）
  | "date" // 格式化日期（formatDate）
  | "money" // MoneyDisplay（精度按 asset_type）
  | "qty" // 持有数量 + 单位（份/股）
  | "moneyRatio" // MoneyWithRatio（金额 + 比率）
  | "sparkline" // 迷你走势图（纯 SVG 折线，#990）
  | "text" // 纯文本 / 枚举映射（#993 新增列：资产类型、所属分组）
  | "notes" // 投资笔记（点击编辑，#1285）
  | "bond" // 可转债条款（#1285/#1393：溢价率 / 强赎状态 / 剩余年限 / 评级）
  | "indexVal" // 指数估值（#1285/#1394：市盈率 / 股息率，中证官方）
  | "drawdown" // 基金最大回撤（#1285/§3.10：口径元数据挂 title）
  | "links" // 跨渠道关联（#1285 §3.8：数量角标 + 浮层）
  | "advisor" // 投顾组合品类差异化指标（#1392：区间收益/回撤/超额/集中度）
  | "manager" // 基金经理品类指标（#4022：综合评分/从业年限/年化/规模/代表作）
  | "fund" // 基金品类指标（#4022：基金经理/区间年化/规模/仓位/评级）
  | "stock" // 个股估值指标（#4035：PE/PB 当前值 + 近 5 年分位）
  | "actions" // 操作列（circle 按钮：置顶/关注/编辑/删除）
  | "fundFlow"; // 资金流（主力净流入，按符号着色：流入红/流出绿）

/** 实时估值可覆盖的字段（来自 getValuationItem 产出） */
export type RealtimeField = "currentPrice" | "changePct";

export interface ColumnDef {
  /** 唯一键，如 "current_price"；以 _ 开头为内置/非数据列（selection/marker/actions） */
  key: string;
  /** 表头文案 */
  label: string;
  /** 渲染器类型 */
  renderer: ColumnRenderer;
  /**
   * 固定宽度（px）。**只给固定列用**（product 左冻结 / _actions 右冻结 / _selection）。
   * 其余列一律用 `minWidth`：EP 仅把「无数字 width」的列纳入容器余量分配，
   * 全列固定宽会导致表格宽度恒等于列宽之和、容器再宽也铺不满（#1421 根因 2）。
   *
   * ── 冻结列契约（design.md「冻结列与横向滚动规范」，2026-09-12 补记）──
   * - 标了 `fixed` 的列**必须给数字 `width`**：EP 用 `ΣrealWidth` 计算冻结区宽度并
   *   据此定位；只给 `minWidth` 会让冻结区随容器变宽而漂移，固定列与中间滚动区错位。
   * - 表格布局恒为：**左侧冻结（product）→ 中间列可横向滚动 → 右侧冻结（_actions）**。
   * - 表格**外框宽度 = 容器宽度**（内容区约 1040px）；列总宽超出时只在表格内部横向滚动，
   *   由 index.vue 的 `overflow-x: clip` 兜底。⚠️ 任何「让表格按 Σ 列宽撑开」的改动
   *   都会造成**页面级**横向滚动条，即 #1341 回归。
   */
  width?: number;
  /** 最小宽度（px）：非固定列的常态写法；容器有余量时由 EP 按比例拉伸以铺满 */
  minWidth?: number;
  align?: "left" | "center" | "right";
  fixed?: "left" | "right";
  /** 排序模式：固定 "custom"（#991 后端排序透传，EP 不做页内排序） */
  sortable?: "custom";
  /**
   * 排序代理字段（#2641）：点击本列表头时交给后端的 `sort_by`。
   *
   * 用于**前端派生列**——它在 `row` 上没有同名字段，直接拿 `key` 去查后端白名单会
   * 「查不到就静默失效」（#1331 的形态）。指定本字段后，排序语义是「按这个后端字段排」，
   * **与列里展示的数值不必是同一个数**。
   *
   * 缺省 = 用 `key` 本身。⚠️ 两列盈亏（`day_pnl` 今日估算 / `yesterday_pnl` 昨日盈亏）
   * 与 `current_price` **不用它**：它们是前端派生值，走客户端整组排序
   * （见 `clientSort.ts`），代理到后端只会按上一交易日收盘排。
   */
  sortBy?: string;
  /**
   * 表头点击时的排序档位循环（EP `sort-orders`，2026-10-30）。
   *
   * 默认档位是「升序 → 降序 → 取消」，对涨跌/金额这类指标反直觉：用户点「今日估算」
   * 想看的是今天赚得最多的，默认升序先把亏得最多的摆上来。这类列写
   * `["descending", "ascending", null]` 让第一次点击即降序。
   *
   * **复合列（带 `sortMetrics`）写两档 `["descending", "ascending"]`**（2026-10-30 二次优化）：
   * 三档循环里「取消」夹在升降之间，于是 `升 → 降` 要先经过「取消」——点一次整表
   * 跳回默认序、再点一次才降序，用户看到的是「顺序乱了一下」。两档循环每次点击都
   * 是换方向，一次到位。代价是这几列不能再点回「默认序」：**这是刻意的取舍**——
   * 涨跌/金额排序是这页的主用法，回默认（置顶 + 更新时间）改用刷新页面或点其它列。
   */
  sortOrders?: ("ascending" | "descending" | null)[];
  /**
   * 复合列的两行数口径（2026-10-30 二次优化）：声明本列有「金额 / 比例」两行数，
   * 表头常驻显示当前口径徽标（`components/CompositeSortHeader.vue`），点击即切换。
   *
   * 缺省 = 普通列（表头只渲染 label）。两行数的**取值**由 `useWatchlistTable`
   * 按列 key 派发（今日估算走 `todayEstimateOf`、昨日盈亏走 `yesterdayPnlOf`、
   * 持仓市值走 `marketValueRatio`…）—— 拆列后**两列必须各用各的函数**，
   * 共用一个会让点表头排出同一串顺序。本字段只声明「叫什么、按哪个后端字段排」。
   */
  sortMetrics?: {
    /** 两个口径在表头/提示里的叫法（列与列不同：涨幅 / 占比 / 收益率） */
    labels: { amount: string; ratio: string };
    /**
     * 「比例」口径交给后端的排序字段。
     *
     * 缺省 = 该列走客户端整组排序（吃实时价 / 前端派生的列，如两列盈亏）；
     * 给了就走后端 `sort_by`（值来自库里的静态快照，跨页一致由后端保证）。
     */
    ratioSortBy?: string;
  };
  /**
   * 开启实时且存在估值项时，用估值项的该字段覆盖静态值（**渲染口径**）。
   *
   * ⚠️ 它**不再决定排序**（2026-10-30）：吃实时价的列一律走客户端整组排序，
   * 取值由 `useWatchlistTable` 里的取数函数决定；两列盈亏各自还要看当前口径
   * （`data.sortMetricOf("day_pnl")` / `sortMetricOf("yesterday_pnl")`）。
   */
  realtimeField?: RealtimeField;
  /** #993 预留：用户是否可隐藏 */
  hideable?: boolean;
  /**
   * #993 新增列：默认隐藏（仅记录在「管理 → 列设置」中被显式开启的列）。
   * 为什么需要它：持久化只存「被隐藏的 key」，若新列默认可见，每次增列都会
   * 直接加宽表格、冲击 #1281 换来的单屏行数。改为默认隐藏后，新列是「可选能力」
   * 而非「默认负担」，老用户升级也不会被旧缓存吃掉新列。
   */
  defaultHidden?: boolean;
  /** #992 预留：是否参与拖拽排序（列顺序） */
  draggable?: boolean;
  /**
   * 视图作用域（#1285 品类差异化；混合视图列集于 #1421/#1422 修订）：
   * - `"mixed"`：混合视图（未按品类筛选）也显示的「通用列」——名称 / 今日估算 /
   *   昨日盈亏 / 最新价 / 走势 / 持有数量 / 持仓市值 / 持仓收益 / 操作
   *   （2026-11-05 拆列后合计 1088px；此前 #2641 起 1036px、2026-11-02 操作列
   *   140→88 后 984px）。
   *   判定标准：**该列对「全部品类」或「全部可交易品类」都成立**且不会恒为 `—`，
   *   同时**放得进预算**——两者取交集才是 mixed（见文件头「表格宽度铁律」）。
   *   走势（`trend`，92px）曾因 1040 预算退到 `"category"`（#2650），2026-10-26
   *   放宽预算后恢复 `"mixed"`；#2641 删掉 96px 的「今日涨跌幅」列后实测回到 1036。
   *   2026-11-05 两列盈亏常驻（owner 拍板接受表格内部横滚），预算定格 1088，
   *   判据唯一出口是 `__tests__/columnBudget.spec.ts` 的 `BUDGET = 1088`。
   * - `"category"`（默认）：仅在「品类视图」（类型筛选命中单一品类）显示；
   *   用户若在「列设置」显式开启，则任何视图都显示（当前标的不适用时渲染 `—`）。
   *   本档只留**真品类专属列**（可转债条款 / 指数估值 / 基金回撤 / 关联 / 投顾指标）。
   */
  scope?: "mixed" | "category";
  /**
   * 适用的资产类型（`asset_type` 小写枚举）；缺省 = 全部类型。
   *
   * 判据是**品类视图**：命中单一品类时，该列只在 `appliesTo` 含它时出现（与 `scope`
   * 无关——`scope` 只回答「混合视图要不要出现」）。缺省会在品类视图里被判为「全品类适用」，
   * 故无行情 / 无持仓语义的列必须显式收敛（见 `QUOTE_TYPES` / `TRADABLE_TYPES` 注释）。
   */
  appliesTo?: string[];
  /** 名称超长时省略并 hover 显示完整内容（对应 el-table-column show-overflow-tooltip） */
  showOverflowTooltip?: boolean;
  /** 渲染器所需额外参数 */
  props?: Record<string, unknown>;
  /**
   * 派生值来源（非 row 直接字段，由 index.vue 注入计算函数）。
   * 如「添加后涨幅」「持仓市值比例」「今日估算」「昨日盈亏」是组合计算，
   * renderer 经 ctx.derived 取。
   *
   * ⚠️ 两套盈亏口径**必须是两个 kind**（2026-11-05 拆列）：
   * `todayEstimate` 只在实时行情有效时有值、`yesterdayPnl` 恒为已确认真实值，
   * 共用一个 kind 就会退回「拿昨天的值冒充今天」的老问题。
   */
  derived?: "addedReturn" | "marketValue" | "todayEstimate" | "yesterdayPnl";
}

/**
 * 自选表格列定义清单（首批，从 index.vue 现有 21 列映射）。
 * 顺序即默认展示顺序；#992 拖拽只改 visibleColumns 顺序数组，不动本源。
 *
 * 新增列会增加表格总宽：页面级横向溢出已由 index.vue 的 flex min-width:0 链兜底
 * （超出视口的部分在 el-table 内部横向滚动，不撑宽页面，见 #1341），故此处无需为
 * 防溢出刻意压窄列宽——保持各列可读性即可。
 */
/**
 * 可交易 / 可持有资产类型：持仓数量、市值、涨跌收益等列**仅对它们有意义**。
 * 指数（不可买）、基金经理、投顾组合（非交易实体）不在此列。
 *
 * 注意（#1421/#1422/#1425，2026-10-26 修订）：本常量同时被用作「可交易品类通用列」的判据——
 * 这些列对 **7 类可交易标的**全部成立，属**可交易品类通用列**而非品类专属列。其中
 * 持有数量 / 持仓市值 / 持仓收益 / 今日估算 / 昨日盈亏 / 走势 已纳入混合视图；
 * 添加后涨幅 / 成本价 仍留在品类视图（混合视图可在「管理 → 列设置」显式开启）。
 * 仅指数 / 经理 / 投顾组合三类在混合视图下渲染 `—`。
 */
export const TRADABLE_TYPES = [
  "stock",
  "etf",
  "fund",
  "money_fund",
  "bond",
  "crypto",
  "reverse_repo"
];

/**
 * 有「行情」的品类：最新价 / 今日估算 / 昨日盈亏（涨跌幅）这类列只对它们有意义。
 *
 * 为什么不能缺省（appliesTo 不写）就等于「全品类适用」：品类视图的列集由 appliesTo 决定，
 * 缺省会被判为「对基金经理也适用」，于是经理视图里会冒出「最新价 / 涨跌幅」这类无意义列
 * （2026-09-11 用户实测反馈）。指数虽然不可买，但有最新点位与涨跌幅，故一并包含。
 */
export const QUOTE_TYPES = [...TRADABLE_TYPES, "index"];

export const watchlistColumnDefs: ColumnDef[] = [
  {
    key: "_selection",
    label: "",
    renderer: "product", // type=selection 无法 renderer 化，仍由 index.vue 模板按 batchMode 注入，本 def 仅作占位/排除项
    width: 48,
    align: "center",
    hideable: false,
    draggable: false,
    props: { builtin: "selection" }
  },
  {
    key: "product",
    label: "代码/名称",
    renderer: "product",
    // design.md「冻结列与横向滚动规范」+ components.md「ProductDisplay 列宽三档」：
    // 自选属「含类型标签且列多需要呼吸感」档，首列 232px 并左侧冻结。
    // 冻结列保持固定 width（不参与余量分配），保证冻结区宽度稳定。
    // 注意：不能用 show-overflow-tooltip——EP 会给单元格加 white-space:nowrap，
    // 会把「名称 / 代码+标签」的两行结构压回一行（#1281 单行压扁式的成因之一）；
    // 长名称由 ProductDisplay 内部 ellipsis + title 全名兜底。
    width: 232,
    fixed: "left",
    sortable: "custom",
    hideable: false,
    draggable: false,
    scope: "mixed"
  },
  {
    /**
     * 当日盈亏（2026-11-05 由 #2640 的「当日盈亏」拆列；2026-11-06 升级为「真实值优先、估值兜底」）：
     * 金额 = (T 价 − T-1 已确认价) × 份额，涨跌幅同分母；随实时行情轮询动态变化。
     *
     * ## 为什么必须和「昨日盈亏」拆成两列
     *
     * 后端 `compute_latest_quote` 只回填到 T-1（#824「T 日不回填」）：
     * `row.current_price` 是 T-1 确认价、`row.prev_close` 是 T-2。
     * 旧列算的是 `(T-1 − T-2)` 却叫「当日盈亏」——盘中显示的是**昨天的真实值**；
     * 开了实时后又把 `T − T-2` 混在一起（多算一天）。现口径：
     *
     * | 列 | 口径 | 数据状态 |
     * |---|---|---|
     * | 当日盈亏（本列） | `(T 价 − T-1 确认价) × 份额` | 真实值优先：股票盘后=收盘价、基金净值公布后=官方净值（确认态，不挂「估」）；未确认用盘中估值价填充并挂「估」 |
     * | 昨日盈亏 | `(T-1 确认价 − T-2 确认价) × 份额` | 已确认真实值，永不跳动 |
     *
     * 口径唯一出口是 `dayPnl.ts` 的 `resolveTodayEstimate`，表格列与顶部汇总条共用。
     * **拿不到实时行情时绝不回落昨日数字**——这一列就空白，真实值去「昨日盈亏」看。
     * 实时源缺 T-1 基准时由 `dayPnl.ts` 兜底 `row.current_price`，不碰 `row.prev_close`。
     *
     * ## 确认态的视觉锚点
     *
     * 列名已写「当日盈亏」。单元格只在**估值态**（`ValuationSourceBadge(status="estimated")`）
     * 挂一枚「估」徽章 + 免责 tooltip（见 `columnRenderers.tsx` 的 renderMoneyRatio）；
     * 已确认真实值（盘后收盘价 / 基金已公布净值）**不挂**徽章，避免把确认值也读成估算。
     * 不做这层区分，两个都是「金额 + 涨幅」的复合列又会被读成两个「今日收益」。
     *
     * ## 位置与默认可见（owner 拍板：两列常驻，接受横向滚动）
     *
     * 排在「名称」之后、「昨日盈亏」之前——越靠左＝今天越需要知道。两列均默认可见；
     * 默认列总宽由 984 → 1088（新增 104px），宽度来源见文件头铁律 1。
     *
     * ## 排序（2026-10-30 整组化，口径 2026-11-05 拆列）
     *
     * 两行数（金额 / 涨跌幅）各排各的：表头口径徽标常驻、点一下即切
     * （`SortMetric` amount / ratio），由 `useWatchlistTable.onSortChange`
     * → `data.setClientSort` 对**全量**结果排。不吃后端 `sort_by`：后端
     * `change_pct` 是上一交易日收盘算的，按它排等于「按昨天的涨幅排」。
     *
     * ## 指数行为什么也在 appliesTo 里
     *
     * 指数没有持仓 → 金额行渲染 `—`，但**涨跌幅成立**（有实时点位与昨收）。
     * #2641 删掉「今日涨跌幅」列后必须由本列接住，否则指数行连涨跌都看不到。
     */
    key: "day_pnl",
    label: "当日盈亏",
    renderer: "moneyRatio",
    appliesTo: QUOTE_TYPES,
    scope: "mixed",
    // 与 created_at / yesterday_pnl 等宽（104）
    minWidth: 104,
    align: "right",
    sortable: "custom",
    // 涨/亏类指标默认「从大到小」：第一次点表头就该看到涨得最多的；
    // 两档循环 → 之后每次点击都是换方向（见 ColumnDef.sortOrders 注释）
    sortOrders: ["descending", "ascending"],
    // 口径徽标常驻表头（¥ = 按金额 / % = 按涨幅），点一下就换 —— 不设 ratioSortBy：
    // 本列吃实时价，两种口径都必须走客户端整组排序
    sortMetrics: { labels: { amount: "金额", ratio: "涨幅" } },
    hideable: true,
    draggable: true,
    derived: "todayEstimate" // value=当日盈亏(元，真实值优先、估值兜底), ratio=当日涨跌幅(%)
  },
  {
    /**
     * 昨日盈亏（2026-11-05 新增）：**上一交易日已确认的真实盈亏**，
     * 金额 + 昨日涨跌幅两行，与实时通道完全无关。
     *
     * `(T-1 确认价 − T-2 确认价) × 份额`，即 `dayPnl.ts` 的 `resolveYesterdayPnl`。
     * 这正是 #2640 那列**实际算出来的数**——此前它被误命名为「当日盈亏」，
     * 用户盘中看到的其实是昨天的值。改名为「昨日盈亏」后，列名与数值终于对齐。
     *
     * 与「今日估算」并排，是 owner 明确要求「一个今天、一个昨天，一眼分得清」；
     * 两列都常驻（接受 1366 屏**表格内部**横向滚动，见文件头铁律 1）。
     *
     * 排序同样走客户端整组：金额口径需要 `(close − prev_close) × qty`，后端没有
     * 这个派生字段；用列自身的纯计算值排，才能保证「序与列里显示的数是同一个数」。
     *
     * `appliesTo: QUOTE_TYPES` 同今日估算：指数无持仓 → 金额 `—`，涨跌幅仍成立。
     */
    key: "yesterday_pnl",
    label: "昨日盈亏",
    renderer: "moneyRatio",
    appliesTo: QUOTE_TYPES,
    scope: "mixed",
    minWidth: 104,
    align: "right",
    sortable: "custom",
    sortOrders: ["descending", "ascending"],
    sortMetrics: { labels: { amount: "金额", ratio: "涨幅" } },
    hideable: true,
    draggable: true,
    derived: "yesterdayPnl" // value=昨日盈亏(元), ratio=昨日涨跌幅(%)
  },
  {
    // 基金经理品类专属列：所属基金公司（后端 enrich 的 manager_company）。
    // 为什么独立成列而不是挤在产品列里：公司是「选人」场景的主要区分维度
    // （同名/同风格经理靠公司区分），232px 的产品列里既排不出层级也读不全
    // （2026-09-11 用户反馈：公司跟名称/代码挤在一格）。
    // 数据仅 asset_type=manager 有值，故 appliesTo 只含 manager。
    key: "manager_company",
    label: "所属公司",
    renderer: "text",
    appliesTo: ["manager"],
    minWidth: 180,
    align: "left",
    hideable: true,
    draggable: true
  },
  // ── 基金经理品类视图核心指标（#4022）──
  // 品类视图默认列由 `categoryViews.ts` 的模板决定（模板覆盖 defaultHidden）；
  // 非模板列（如 manager_fund_count）在品类视图默认隐藏，可在列设置中开启。
  // 均不加 sortable：展示专用字段不在后端 USER_SORTABLE_FIELDS 白名单内。
  {
    key: "manager_score",
    label: "综合评分",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_tenure",
    label: "从业年限",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 112,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_annualized",
    label: "任职年化",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_max_drawdown_3y",
    label: "近3年回撤",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_sharpe_3y",
    label: "近3年夏普",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 92,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_volatility_3y",
    label: "近3年波动",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "manager_scale",
    label: "在管规模",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_best_return",
    label: "最佳回报",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_representative",
    label: "代表作",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 180,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    key: "manager_fund_count",
    label: "在管基金数",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    // 代表作投资风格标签（#2044 纯函数判据，#4024 默认隐藏可选列）：
    // concentration / industry / size 三维度，数据不足维度缺席，无标签显 —
    key: "manager_style_labels",
    label: "投资风格",
    renderer: "manager",
    appliesTo: ["manager"],
    minWidth: 160,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "created_at",
    label: "添加自选日",
    renderer: "date",
    // 添加自选日与品类无关（appliesTo 缺省＝全部品类都会走到），属通用列（#1421）
    scope: "mixed",
    minWidth: 104,
    align: "center",
    sortable: "custom",
    hideable: true,
    draggable: true,
    // #2640 降为可选列：默认集要腾出等量宽度给当时的「当日盈亏」（铁律 1
    // 「加一列必须减一列」）。选它而不是别的：添加日期是**一次性历史**，看完即不再变化；
    // 盈亏是每日变动的主数据。
    // ⚠️ 2026-11-05 拆成「今日估算 / 昨日盈亏」两列时**没有**再减一列（owner 拍板两列
    // 常驻、接受横滚），故这条「进一出一」在本次不适用；预算 984 → 1088，见文件头铁律 1。
    defaultHidden: true
  },
  {
    key: "current_price",
    label: "最新价",
    renderer: "money",
    // 混合视图显示（scope mixed）；品类视图下只对「有行情」的品类出现（QUOTE_TYPES）
    appliesTo: QUOTE_TYPES,
    minWidth: 96,
    align: "right",
    sortable: "custom",
    // 价格同样「高的在前」更符合直觉；且它走客户端整组排序（实时价，见 clientSort.ts）
    sortOrders: ["descending", "ascending", null],
    realtimeField: "currentPrice",
    scope: "mixed",
    hideable: true,
    draggable: true,
    // #1104：无行情且未命中实时通道时没有价（如组合 / 经理行、行情未回补的标的），
    // 必须渲染 -- 而不是 0.00——0.00 会被误读成「跌到底」。
    // 静态价来自最近交易日收盘价 / 确认净值时，renderer 用 price_as_of 标注数据日期。
    props: { nullable: true }
  },
  // ── 「今日涨跌幅」列已删除（#2641）；2026-11-05 拆列后口径与排序都不再沿用旧说明 ──
  // #2641 当时的理由：独立列与「当日盈亏」的百分比行是同一个数
  // （`(现价 − 昨收) / 昨收`），并排等于画两遍，代价 96px；删掉后默认列宽
  // 1132 → 1036，「按涨跌幅排序」由当日盈亏列 `sortBy: "change_pct"` 代理到后端。
  //
  // ⚠️ 这两条**都已被后续修订覆盖**，别照着旧注释改代码：
  // - 2026-10-30 整组化：盈亏列不再设 `sortBy`（后端 change_pct 是上一交易日收盘，
  //   按它排等于「按昨天的涨幅排」），改走客户端整组排序（`clientSort.ts`）。
  // - 2026-11-05 拆列：`day_pnl` 改名为「今日估算」（`(T 实时价 − T-1) × 份额`，
  //   盘中估算、只在 source=realtime 时有值），另新增 `yesterday_pnl`「昨日盈亏」
  //   （`(T-1 − T-2) × 份额`，已确认真实值）。两列**不是同一个数**，也不再是
  //   #2641 所说的「现价 − 昨收」——详见 `dayPnl.ts` 头部与两列定义注释。
  // 依赖 `row.change_pct` 的渲染器不受影响：`holding_pnl` 列的 `props.ratioKey` 默认值
  // 仍是它，读的是行字段而非列定义。
  // ── 可转债品类专属列（#1285 消费侧 / #1393）──
  // 决策核心是「条款博弈」：强赎状态优先于行情，故紧随涨跌幅之后。
  // scope 缺省 = "category"：仅「可转债」品类视图显示；appliesTo=["bond"] 保证其他
  // 品类视图不出现。数据来自后端 convertible_bond_terms enrich（未落库时渲染 `—`）。
  // 不加 sortable：后端排序白名单暂未登记 bond_* 字段。
  {
    key: "bond_premium_rate",
    label: "转股溢价率",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true
  },
  // ── 可转债品类视图补充列（#4022）：价格 / 双低 / 转股价值 / 剩余规模 / 正股 ──
  // 品类视图默认列由 `categoryViews.ts` 模板决定；下修三列等改为非模板列（设置可选）。
  {
    key: "bond_price",
    label: "转债价格",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 92,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_double_low",
    label: "双低",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_convert_value",
    label: "转股价值",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_remain_size",
    label: "剩余规模",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_stock_name",
    label: "正股",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 104,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    // 复合列：强赎状态 + 天计数（如「已满足强赎条件 3/15」），完整文案在 title
    key: "bond_redeem",
    label: "强赎状态",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 148,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    // 由 bond_maturity_date 现算（不新增后端字段），title 显示到期日
    key: "bond_remain_years",
    label: "剩余年限",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_rating",
    label: "评级",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 84,
    align: "center",
    hideable: true,
    draggable: true
  },
  {
    // 正股市净率（#1400 / #2575）：判断转债贵不贵的分母。
    // 数据源东财 RPT_BOND_CB_LIST 的 quoteColumns 关联带出（免 cookie，覆盖 99.1%）。
    key: "bond_stock_pb",
    label: "正股PB",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 92,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    // 到期税前收益 YTM（#1400 / #2575）：单利年化持有到期总回报，口径同集思录。
    // **深度价内债后端不出此值**（持有到期不成立，算出来是 -500% 这类无意义数），
    // 故缺值显 `—`，不用 0 兜底。
    key: "bond_ytm",
    label: "到期收益",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    // 下修历史三列（#2585 PR2）：判断「下修意愿」——离触发线越近、下修概率越高，
    // 频繁下修的发行人后续再下修概率更高。数据来自 convertible_bond_adjust_logs
    // 落库快照（集思录 adj_logs，免 cookie）；job 未抓过 / 确无下修记录显 `—`。
    // 日期与底价均取**最近一次**下修（底价随每股净资产逐次变化，非固定条款）。
    key: "bond_adjust_count",
    label: "下修次数",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_last_adjust_date",
    label: "最近下修日",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "bond_adjust_floor_price",
    label: "下修底价",
    renderer: "bond",
    appliesTo: ["bond"],
    minWidth: 92,
    align: "right",
    hideable: true,
    draggable: true
  },
  // ── 指数品类专属列（#1285 消费侧「指数」/ #1394）──
  // 来源中证指数官方估值文件（免 cookie）。官方只下发近约 20 个交易日，
  // 故「历史分位」暂不提供（见 #1394 讨论）；估值日期挂在 title 上，口径透明。
  {
    key: "index_pe",
    label: "市盈率",
    renderer: "indexVal",
    appliesTo: ["index"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "index_dividend_yield",
    label: "股息率",
    renderer: "indexVal",
    appliesTo: ["index"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  // ── 基金品类专属列（#1285 消费侧「基金」/ §3.10）──
  // 口径元数据（窗口/频率/复权/截至）随值下发并挂在列 title —— §3.10 明确要求
  // 「存口径元数据，不只存数字」，否则同一列在不同基金间不可比。
  // 本期仅 fixed_3y（近 3 年）一档；主动权益类的「现任经理任期」档依赖经理任期与
  // 历任业绩数据（未接入），届时只需改后端 basis 选择逻辑，本列无需改动。
  {
    key: "fund_max_drawdown",
    label: "最大回撤",
    renderer: "drawdown",
    appliesTo: ["fund"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  // ── 基金品类视图核心指标（#4022）──
  // 默认可见列由 `categoryViews.ts` 模板决定；区间/年化收益来自近 3 年净值预取
  // （页内批量补算，不新增上游抓取）。均不加 sortable（展示专用字段）。
  {
    key: "fund_manager",
    label: "基金经理",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 150,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_return_1m",
    label: "近1月",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_return_1y",
    label: "近1年",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_return_3y",
    label: "近3年",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_return_ytd",
    label: "今年以来",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_annualized_3y",
    label: "近3年年化",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_scale",
    label: "规模",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 92,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    // 同类夏普分位（0-100 越高越好）：默认隐藏列设置可选；依赖 fund_risk_metrics
    // 快照覆盖（本地当前口径仅部分自选有值），无快照 / 同类样本不足 5 显 —（#4024）
    key: "fund_sharpe_peer_percentile",
    label: "夏普同类分位",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // P6-3 #4196：机构占总份额比例（%，定期报告正文 / F10 cyrjg）；列设置可选，默认隐藏
    key: "fund_institution_ratio",
    label: "机构占比",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 92,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // P6-3 #4196：经理自持份额区间（万份，不折算精确占比）；「利益一致性」事实排序列，
    // sortBy 走后端白名单 evidence_alignment（已披露优先、区间下限降序，未披露恒末尾）
    key: "fund_manager_holding",
    label: "利益一致性（经理自持）",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 148,
    hideable: true,
    draggable: true,
    defaultHidden: true,
    sortable: "custom",
    sortBy: "evidence_alignment",
    sortOrders: ["descending", "ascending", null]
  },
  {
    // P6-3 #4196：资金加权差 = 本期加权平均净值利润率 − 份额净值增长率（百分点），
    // 与用户账户 XIRR 分母不同，不混用；缺同期披露显「—」
    key: "fund_weighted_gap",
    label: "资金加权差",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 100,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 现任经理任期年化（%，两点净值口径，共管取最早任期起点）：默认隐藏可选列；
    // 覆盖不足 365 天或净值缺失显 —（#4024）
    key: "fund_manager_tenure_return",
    label: "经理任期年化",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 112,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "fund_type",
    label: "基金类型",
    renderer: "text",
    appliesTo: ["fund"],
    minWidth: 104,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_company",
    label: "基金公司",
    renderer: "text",
    appliesTo: ["fund"],
    minWidth: 140,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_equity_position",
    label: "股票仓位",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_dominant_style",
    label: "风格",
    renderer: "text",
    appliesTo: ["fund"],
    minWidth: 96,
    align: "left",
    hideable: true,
    draggable: true
  },
  {
    key: "fund_morningstar_rating",
    label: "晨星评级",
    renderer: "fund",
    appliesTo: ["fund"],
    minWidth: 88,
    align: "center",
    hideable: true,
    draggable: true
  },
  {
    // 跨渠道关联入口（#1285 §3.8「数量标记 + 浮层」）：hover 浮层列出关联标的名。
    // #2503：appliesTo 补 `fund` —— `etf_feeder` 层数据已入库（本地实测 1486 条），
    // 但本列只认 index/etf，场外联接行看不到「对应场内」入口：数据双向可查、
    // 界面上查不到，等于只写不读（与数据策略「新表必须有读路径」相反）。
    // **不新增列**（默认列集 1088px 已用满，见铁律 1）：复用本列，
    // 靠 `link_type` 在浮层里分区块区分场内/场外。
    // 覆盖率口径（名称匹配 41.1% < 90% 门槛）本期不动；无关联渲染 `—`。
    key: "links",
    label: "关联",
    renderer: "links",
    appliesTo: ["index", "etf", "fund"],
    minWidth: 84,
    align: "center",
    hideable: true,
    draggable: true
  },
  {
    // 近 3 个月收盘迷你走势（#990 / #1864）：数据源 price_history，无数据降级 --
    //
    // 2026-10-26 口径修订（owner 拍板）：**恢复 `"mixed"`，混合视图默认显示**。
    // 理由：自选页默认落在「持仓」分组（混合视图），而持仓里必然要关注持仓产品的
    // 走势——把它藏到品类视图等于让最常用的视图少一块核心信息，#2650 的
    // 「列设置可开回来」也不成立（见 columnGroups.ts 的说明：设置面板当时根本
    // 找不到本列）。
    // 预算账（现行 1088，2026-11-05 拆列后实测即用满）：
    // 232(product)+104(今日估算)+104(昨日盈亏)+96(最新价)+92(走势)+104(持有数量)
    // +140(持仓市值)+128(持仓收益)+88(操作) = 1088。
    // （#2641 删 96px 涨跌幅列后 1036；2026-11-02 操作列 140→88 后 984；
    //  2026-11-05 新增「昨日盈亏」104px → 1088。owner 拍板两列盈亏常驻、
    //  接受 1366 屏**表格内部**横滚，故这次加列没有按「进一出一」减列。）
    // 判据：`__tests__/columnBudget.spec.ts` 的 `BUDGET = 1088`，并单独断言本列
    // 与两列盈亏都在默认集内（防被静默移出）。
    key: "trend",
    label: "走势",
    renderer: "sparkline",
    appliesTo: TRADABLE_TYPES,
    scope: "mixed",
    // 图形 72×22（#1281 第二轮：20px 高在 54px 行高里显得过扁，回调到 22px）+
    // 左右各 10px 留白 = 92px 列宽
    minWidth: 92,
    align: "center",
    hideable: true,
    draggable: true
  },
  {
    key: "holding_quantity",
    label: "持有数量",
    renderer: "qty",
    appliesTo: TRADABLE_TYPES,
    // 对全部 7 类可交易标的都成立 → 可交易品类通用列（#1421 纳入混合视图）
    scope: "mixed",
    minWidth: 104,
    align: "right",
    sortable: "custom",
    hideable: true,
    draggable: true
  },
  {
    key: "position_market_value",
    label: "持仓市值",
    renderer: "moneyRatio",
    appliesTo: TRADABLE_TYPES,
    // 对全部 7 类可交易标的都成立 → 可交易品类通用列（#1421 纳入混合视图）
    scope: "mixed",
    // 两行堆叠（金额在上、占比在下）：列宽只需容纳 `¥109,600.00`（约 96px）
    // + 单元格左右 padding，140px 留有余量
    minWidth: 140,
    align: "right",
    sortable: "custom",
    sortOrders: ["descending", "ascending"],
    // 与两列盈亏同一套「口径」机制（2026-10-30 二次优化）：金额（¥）/ 占比（%）。
    // ⚠️ 两种口径的**顺序恒等**：占比 = 市值 ÷ 投资类总市值，分母对全表是同一个常数
    // （`useInvestmentTotalMv`，跨分组稳定），故按占比排与按金额排必然同序。
    // 仍然提供切换是为了三列口径交互一致；真要说区别，只有「分母取不到」时
    // 占比整列为 null（全部垫底），而金额仍能排 —— 这是缺值语义，不是口径差异。
    sortMetrics: {
      labels: { amount: "金额", ratio: "占比" },
      ratioSortBy: "position_market_value"
    },
    hideable: true,
    draggable: true,
    derived: "marketValue" // value=position_market_value, ratio=marketValueRatio(row)
  },
  {
    key: "added_return",
    label: "添加后涨幅",
    renderer: "moneyRatio",
    appliesTo: TRADABLE_TYPES,
    // #1425：140px 放不进默认预算，回到「列设置可选」（默认隐藏）。
    // 2026-10-26 预算放宽到 1132 后，默认集已被走势列占满（232+96+96+92+104+140+128+104+140），
    // 本列仍不回到默认集——「添加后涨幅」是一次性结论，优先级低于每日变动的持仓数据；
    // 若后续确要进默认集，必须同时说明宽度来源（铁律 1）。
    // 本次（2026-09-12）回归即此：注释写「回到可选」却漏写 defaultHidden，致其默认可见，
    // 默认列 1150px 超预算 110px、复现 #1341 式横滚 + 固定列消失。
    scope: "mixed",
    // 同持仓市值：两行堆叠，140px
    minWidth: 140,
    align: "right",
    sortable: "custom",
    hideable: true,
    defaultHidden: true,
    draggable: true,
    // 也是「金额 + 涨幅」两行数，但**不挂 sortMetrics**（2026-10-30）：后端只有
    // `added_return`（金额口径）一个排序键，没有 added_return_pct；挂上口径徽标
    // 就会出现「切到涨幅但顺序不变」的假控件。要补齐需后端加排序键，另开卡。
    derived: "addedReturn" // value=addedReturnAmount(row), ratio=addedReturnPct(row)
  },
  {
    key: "holding_pnl",
    label: "持仓收益",
    renderer: "moneyRatio",
    appliesTo: TRADABLE_TYPES,
    // 对全部 7 类可交易标的都成立 → 可交易品类通用列（#1421 纳入混合视图）
    scope: "mixed",
    // 无货币符号（showCurrency=false），宽度需求小于另两个金额列
    minWidth: 128,
    align: "right",
    sortable: "custom",
    sortOrders: ["descending", "ascending"],
    // 与两列盈亏同一套「口径」机制（2026-10-30 二次优化）：金额（¥）/ 收益率（%）。
    // 这两行是**真正的两个量**：同样赚 1 万，五万本金是 +20%、百万本金是 +1%，
    // 「谁赚得多」与「谁赚得高效」必须各排各的。
    // 两个字段后端都在 `USER_SORTABLE_FIELDS` 里，故走后端排序（跨页一致），
    // 不像两列盈亏那样需要客户端整组（本列主行取自 positions 快照，不吃实时价）。
    sortMetrics: {
      labels: { amount: "金额", ratio: "收益率" },
      ratioSortBy: "holding_pnl_percent"
    },
    hideable: true,
    draggable: true,
    // value=holding_pnl, ratio=holding_pnl_percent（renderer 内对持仓量为 0 时置 null）
    // estimatePnl（#1104）：实时估值开启**且拿到真实行情**时，本列追加第三行「估」副行
    // （引擎按实时价与成本价算出的盈亏，口径与「持仓收益」同源）。
    // 列宽**不加**：副行是「16px 徽章 + 金额」，128px 内放得下；而默认列集本就占满
    // 1088px 预算（铁律 1，2026-11-05 拆列后），加宽会触发更多横向滚动。
    props: { ratioKey: "holding_pnl_percent", estimatePnl: true }
  },
  {
    // 主力净流入（#watchlist 资金面）：东财资金流实时取，A 股/港/美股票与 ETF 适用；
    // 基金/指数/可转债无此口径，相应行渲染 `--`。红=净流入 / 绿=净流出（A 股习惯）。
    // 默认隐藏（#993 约定新列默认隐藏，不冲击默认表格宽度预算）；用户在「列设置」显式开启。
    key: "main_inflow",
    label: "主力净流入",
    renderer: "fundFlow",
    appliesTo: ["stock", "etf"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 所属板块（#watchlist 资金面）：东财资金流 f100（所属行业），与主力净流入同源。
    // 默认隐藏（同上）；开启后任何视图都显示，非 stock/etf 行渲染 `--`。
    key: "sector",
    label: "所属板块",
    renderer: "text",
    appliesTo: ["stock", "etf"],
    minWidth: 132,
    align: "left",
    showOverflowTooltip: true,
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 个股 PE(TTM) 当前值 + 近 5 年分位（#4035）：stock_valuations 每日落库，
    // Wind 股票域，目标池 active 持仓 ∪ 自选 A 股；默认隐藏可选列（不进预算/排序白名单）。
    // 亏损股负 PE 由适配器丢弃为 null，前端显 —（不写 0）。
    key: "stock_pe",
    label: "PE(TTM)",
    renderer: "stock",
    appliesTo: ["stock"],
    minWidth: 112,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 个股 PB(LF) 当前值 + 近 5 年分位（#4035）：口径同上，默认隐藏可选列。
    key: "stock_pb",
    label: "PB(LF)",
    renderer: "stock",
    appliesTo: ["stock"],
    minWidth: 112,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  // ── #993(a) 新增候选列 ──
  // 数据全部来自后端既有字段或前端可派生，不改动后端接口契约（符合 #993 范围边界）。
  // 均带 defaultHidden：新列是「可选能力」而非「默认负担」，避免加宽表格
  // 冲击 #1281 换来的单屏行数；用户在「管理 → 列设置」中勾选后才展示。
  // 例外：`holding_cost_price`（成本价）已于 #1422 纳入混合视图并去掉 defaultHidden
  //（理由见该列注释）；其余各列仍默认隐藏。
  // 排序（#1332）：后端 _USER_SORTABLE_FIELDS 已放开 holding_cost_price/type_label/
  // updated_at/groups，故下方四列均标 sortable:"custom"（排序透传后端，#991 同款）；
  // groups 为多值字段，排序语义取首个分组（group_ids 首个，字典序），见后端 _user_sort_metric。
  {
    // 加权成本均价（后端 holding_cost_price，positions 表汇总）
    key: "holding_cost_price",
    label: "成本价",
    renderer: "money",
    appliesTo: TRADABLE_TYPES,
    // #1332：开放列内排序（白名单已登记）；无真实持仓时显示 --
    sortable: "custom",
    // #1425：回到 #993 的「新增候选列默认隐藏」语义——默认列集占满预算
    // （当时 1132px，现行 1088px），成本价 96px 不进默认集；
    // 用户在「管理 → 列设置」勾选后任何视图都显示。
    // 未持仓的自选标的该列渲染 `--`（props.nullable），属预期，不视为无效列。
    props: { nullable: true },
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 资产类型中文标签（后端动态字段 type_label）
    key: "type_label",
    label: "资产类型",
    renderer: "text",
    // #1332：开放列内排序（白名单已登记 type_label）
    sortable: "custom",
    minWidth: 104,
    align: "center",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 所属分组：group_ids → 分组名（id→名称映射由 ctx.groupNames 注入 index.vue）
    // #1332：多值字段排序语义——按首个分组（group_ids 首个，字典序），见后端 _user_sort_metric
    key: "groups",
    label: "所属分组",
    renderer: "text",
    // #1332：开放列内排序（白名单已登记 groups，后端按 group_names 首个名排）
    sortable: "custom",
    minWidth: 132,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "updated_at",
    label: "更新时间",
    renderer: "date",
    minWidth: 112,
    align: "center",
    sortable: "custom", // #1332：后端排序白名单已放开 updated_at（ISO 字符串字典序即时间序）
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 备注编辑（#1285）。必须 defaultHidden:true —— 遵循本文件 #993 约定「新列默认隐藏」：
    // 新列若默认可见，会直接加宽表格、顶出横向滚动条（#1381 曾误设 false 而复现该回归）。
    // 用户经「管理 → 列设置」显式开启；编辑入口见列 renderer（点击整格打开 NotesEditorDialog）。
    key: "notes",
    label: "备注",
    renderer: "notes",
    minWidth: 180,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  // ── 投顾组合品类专属列（#1392 投顾品类差异化指标）──
  // 数据来自后端 AdvisorPortfolio enrich（区间收益/回撤/超额/集中度）。
  // scope 默认 "category" + appliesTo:["portfolio"]：仅投顾组合品类视图显示
  // （用户按「投顾组合」类型筛选时）；均 defaultHidden:true（#993 约定新列默认隐藏，
  // 用户在「列设置」显式开启，不打扰老用户与默认表格宽度）。
  // 排序：后端 _USER_SORTABLE_FIELDS 暂未登记 return_*/advisor_*，故不加 sortable。
  {
    key: "return_1w",
    label: "近1周",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "return_1m",
    label: "近1月",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "return_1y",
    label: "近1年",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "return_ytd",
    label: "今年以来",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "return_since_incep",
    label: "成立以来",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "max_drawdown",
    label: "最大回撤",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "excess_return",
    label: "超额收益",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_benchmark",
    label: "业绩基准",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 120,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_holding_count",
    label: "持仓基金数",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_concentration",
    label: "持仓集中度",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 112,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  // ── 且慢组合补充列（#1468）──
  // 区间收益（近1日/近1季/近半年）、风险指标（波动率/夏普）来自 GetStrategyDetails 实时抓取；
  // 配置目标 / 产品类型 / 策略简介 / 净值 / 官方链接来自 advisor_catalog 策展 + 概览落库。
  // 口径与上面 #1392 列一致：scope 默认 category + appliesTo:["portfolio"]，
  // 均 defaultHidden:true（#993「新列默认隐藏」，不冲击默认表格宽度预算）。
  {
    key: "return_1d",
    label: "近1日",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "return_1q",
    label: "近1季",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "return_6m",
    label: "近半年",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "volatility",
    label: "年化波动率",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 104,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "sharpe_ratio",
    label: "夏普比率",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_allocation_label",
    label: "配置目标",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_product_type",
    label: "产品类型",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 104,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 净值日期不单独开列，挂在本列 title（「截至 YYYY-MM-DD」），避免多一列挤占宽度
    key: "advisor_nav",
    label: "组合净值",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 96,
    align: "right",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_strategy_summary",
    label: "策略简介",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 200,
    align: "left",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    key: "advisor_source_url",
    label: "官方链接",
    renderer: "advisor",
    appliesTo: ["portfolio"],
    minWidth: 88,
    align: "center",
    hideable: true,
    draggable: true,
    defaultHidden: true
  },
  {
    // 操作列（2026-11-02 收敛为「2 常驻 + ··· 菜单」，方案 B）：
    // 常驻「置顶 / 特别关注」——仅有的两个**状态型**操作（实心图钉=已钉、暖橙星=已关注），
    // 收进菜单就丢掉状态展示；「加入分组 / 问这个 / 移除」进 ··· 菜单，移除单独置底并标 danger。
    // 宽度 140 → 88：24×3（两按钮 + ···）+ 4×2 gap + 4 余量 = 84，取 88 留 1 个 gap 的余量。
    // 默认列总宽 1036 → 984，当时 1040 预算的余量随之扩大。
    // （现行：2026-11-05 拆列后 1088，判据见 `__tests__/columnBudget.spec.ts`。）
    //
    // 历史（2026-09-05 回归）：曾把按钮拆到产品列 hover 图标，但 fixed 列 hover 状态
    // 在 EP 中不稳定，出现「有的行 hover 不出现」——回到固定的右固定操作列。
    // 状态以按钮图标颜色表达（置顶品牌色 / 关注暖橙），不依赖 JS hover 同步。
    key: "_actions",
    label: "操作",
    renderer: "actions",
    width: 88,
    align: "center",
    fixed: "right",
    scope: "mixed",
    hideable: false,
    draggable: false
  }
];

/**
 * 默认可见列（排除内置 selection——它由模板按 batchMode 条件注入）。
 * 原独立 marker（置顶/关注状态列）已删除：状态改为 product 列内联 + 置顶行底色，
 * 故 defs 中仅保留 selection 与 actions 两个内置列，不再有 marker。
 * #993 表头自定义：基于 hideable + 用户列顺序偏好（localStorage）过滤/重排得到 visibleColumns。
 * #992 拖拽排序：只改此顺序数组（持久化），不动 watchlistColumnDefs 源定义。
 */
export function getDefaultVisibleColumns(): ColumnDef[] {
  return watchlistColumnDefs.filter(d => d.key !== "_selection");
}

/**
 * ── 列分组（设置面板「表格列显示」按品类归类，2026-09-12）──
 * 用户原声：列设置里「全部字段摊在一块，不知道哪一个是哪一品类的」、没有组织性。
 * 现按数据语义归组，设置面板据此分组渲染，让用户对每一类分别控制显隐。
 * 分组是纯 UI 归类，**不影响**表格视图作用域逻辑（isVisibleInView 仍按 scope/appliesTo）；
 * 集中映射表维护，不改动各 ColumnDef 对象的 width/scope/appliesTo（已测逻辑零触碰）。
 */
export type ColumnGroup =
  | "general" // 通用字段：名称、行情与持仓等所有类别共用的基础列
  | "bond" // 可转债专属条款
  | "index" // 指数专属估值
  | "fund" // 基金专属回撤
  | "manager" // 基金经理专属
  | "portfolio" // 投顾组合专属区间指标
  | "stock" // 个股专属估值（#4035：PE/PB + 5 年分位）
  | "extra"; // 补充字段：默认隐藏、跨品类，开启后任何视图都显示

/** 分组展示顺序与文案（设置面板渲染顺序即此；desc 说明该组适用场景） */
export const COLUMN_GROUP_META: {
  key: ColumnGroup;
  title: string;
  desc: string;
}[] = [
  {
    key: "general",
    title: "通用字段",
    desc: "名称、行情与持仓等所有类别共用的基础列"
  },
  { key: "bond", title: "可转债", desc: "仅在「可转债」品类视图显示的条款列" },
  { key: "index", title: "指数", desc: "仅在「指数」品类视图显示的估值列" },
  { key: "fund", title: "基金", desc: "仅在「基金」品类视图显示的指标列" },
  {
    key: "manager",
    title: "基金经理",
    desc: "仅在「基金经理」品类视图显示的指标列"
  },
  {
    key: "portfolio",
    title: "投顾组合",
    desc: "仅在「投顾组合」品类视图显示的区间指标"
  },
  {
    key: "stock",
    title: "个股",
    desc: "仅在「个股」品类视图显示的估值列（PE/PB + 5 年分位）"
  },
  {
    key: "extra",
    title: "补充字段",
    desc: "默认隐藏、跨品类，开启后任何视图都显示"
  }
];

/** key → 分组：集中维护，覆盖全部 hideable 列；缺省兜底 extra（补充字段） */
const COLUMN_GROUP_MAP: Record<string, ColumnGroup> = {
  // 通用（混合视图基础列 / 行情 / 持仓类）
  created_at: "general",
  current_price: "general",
  trend: "general",
  holding_quantity: "general",
  position_market_value: "general",
  added_return: "general",
  holding_pnl: "general",
  day_pnl: "general", // 当日盈亏（2026-11-05 拆列，2026-11-06 升级为真实值优先、估值兜底）
  yesterday_pnl: "general", // 昨日盈亏（2026-11-05 新增，已确认真实值）
  // 可转债条款
  bond_premium_rate: "bond",
  bond_price: "bond",
  bond_double_low: "bond",
  bond_convert_value: "bond",
  bond_remain_size: "bond",
  bond_stock_name: "bond",
  bond_redeem: "bond",
  bond_remain_years: "bond",
  bond_rating: "bond",
  bond_stock_pb: "bond",
  bond_ytm: "bond",
  // 下修历史三列（#2585 PR2）
  bond_adjust_count: "bond",
  bond_last_adjust_date: "bond",
  bond_adjust_floor_price: "bond",
  // 指数估值
  index_pe: "index",
  index_dividend_yield: "index",
  // 基金
  fund_max_drawdown: "fund",
  fund_manager: "fund",
  fund_return_1m: "fund",
  fund_return_1y: "fund",
  fund_return_3y: "fund",
  fund_return_ytd: "fund",
  fund_annualized_3y: "fund",
  fund_scale: "fund",
  fund_type: "fund",
  fund_company: "fund",
  fund_equity_position: "fund",
  fund_dominant_style: "fund",
  fund_morningstar_rating: "fund",
  fund_sharpe_peer_percentile: "fund",
  fund_manager_tenure_return: "fund",
  // 基金经理
  manager_company: "manager",
  manager_score: "manager",
  manager_tenure: "manager",
  manager_annualized: "manager",
  manager_scale: "manager",
  manager_best_return: "manager",
  manager_representative: "manager",
  manager_fund_count: "manager",
  manager_max_drawdown_3y: "manager",
  manager_sharpe_3y: "manager",
  manager_volatility_3y: "manager",
  manager_style_labels: "manager",
  // 投顾组合区间指标
  return_1w: "portfolio",
  return_1m: "portfolio",
  return_1y: "portfolio",
  return_ytd: "portfolio",
  return_since_incep: "portfolio",
  max_drawdown: "portfolio",
  excess_return: "portfolio",
  advisor_benchmark: "portfolio",
  advisor_holding_count: "portfolio",
  advisor_concentration: "portfolio",
  // #1468 且慢组合补充列
  return_1d: "portfolio",
  return_1q: "portfolio",
  return_6m: "portfolio",
  volatility: "portfolio",
  sharpe_ratio: "portfolio",
  advisor_allocation_label: "portfolio",
  advisor_product_type: "portfolio",
  advisor_nav: "portfolio",
  advisor_strategy_summary: "portfolio",
  advisor_source_url: "portfolio",
  // 补充字段（默认隐藏、跨品类）
  holding_cost_price: "extra",
  type_label: "extra",
  groups: "extra",
  updated_at: "extra",
  notes: "extra",
  links: "extra",
  // 个股估值（#4035）：PE(TTM) / PB(LF) + 近 5 年分位
  stock_pe: "stock",
  stock_pb: "stock",
  // 资金面（#watchlist）：主力净流入 / 所属板块，默认隐藏、跨品类，开启后任何视图都显示
  main_inflow: "extra",
  sector: "extra"
};

/** 取列的分组（缺省 extra），供设置面板分组渲染 */
export function getColumnGroup(key: string): ColumnGroup {
  return COLUMN_GROUP_MAP[key] ?? "extra";
}
