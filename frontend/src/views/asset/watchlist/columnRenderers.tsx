/**
 * watchlist 自选表格单元格渲染器注册表
 *
 * 对应 issue #995（umbrella #1022）。
 * 与 columnDefs.ts 配套：模板 v-for 列定义，按 def.renderer 分发到本文件的函数式组件。
 *
 * 核心职责（设计文档 §4）：把 index.vue 模板里散落的
 *   v-if="realtimeEnabled && getValuationItem(row.symbol)"
 * 双分支「实时覆盖静态」逻辑，内聚进 money renderer，模板不再出现双分支。
 *
 * 约束（AGENTS.md / realtime-data-sources.md）：不得在此新开 JSONP 通道；
 * 实时数据一律来自 ctx.getValuationItem（useRealtimeQuotes 链路）。
 *
 * ── 维护者须知 ──
 * #995 步骤 3 已完成：index.vue 已切换到全量 columnDefs 驱动，
 * product/actions 均由本注册表渲染（selection 因 type="selection"
 * 无法 renderer 化，仍由 index.vue 模板按 batchMode 注入）。
 * 后续改 product/actions 交互只需改本文件，不再有 index.vue 模板副本。
 *
 * #1281 第四轮（2026-09-04）：独立 marker 列已取消。
 * ⚠️ 上一版注释写「状态标记内联到 product 列（renderRowMarks）、操作列精简为单个移除按钮」，
 * 但**这两件事都没有落到代码里**：product 列没有任何行内标记，操作列一度长到 5 个按钮
 * （#1764 加了「加入分组」「问这个」）。注释与实现分叉了近两个月无人发现——因为没有任何
 * 东西会因此变红。现状以 `renderActions` 为准，改动前请先读它，不要信这段历史叙述。
 *
 * 2026-11-02（操作列收敛，方案 B）：常驻**置顶 + 特别关注**两个状态型按钮（它们是
 * 仅有的两种「需要一眼看出当前状态」的操作，因此状态由图标形态与颜色表达、不能收进菜单），
 * 「加入分组 / 问这个 / 移除」收进 ··· 下拉菜单，移除单独置底并以 danger 色隔离。
 */

import { h, type FunctionalComponent, type VNode } from "vue";
import {
  ElButton,
  ElDropdown,
  ElDropdownItem,
  ElDropdownMenu,
  ElTooltip
} from "element-plus";
import { Icon as IconifyIconOffline } from "@iconify/vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import MoneyWithRatio from "@/components/MoneyWithRatio/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
// #1864：标签折叠为可披露的 +N，不再硬塞进 20px 元信息行
import OverflowChips from "@/components/ProductDisplay/OverflowChips.vue";
import type { OverflowChip } from "@/components/ProductDisplay/overflowChips";
import PnlEstimateLine from "@/components/PnlEstimateLine/index.vue";
import ValuationSourceBadge from "@/components/ValuationSourceBadge/index.vue";
import { ESTIMATE_DISCLAIMER } from "@/composables/usePositionValuation";
import {
  getAdvisorPlatformLabel,
  isCompositeAssetType
} from "@/constants/advisorPlatform";
import { formatDate } from "@/utils/date";
import { marketBadgeOf } from "@/utils/marketBadge";
import { evidenceOf, resolveReportMgrCode } from "./evidenceAlignment";
import { pricePrecision } from "@/utils/pricePrecision";
import { formatFundFlowAmount } from "@/utils/fundFlowFormat";
import type { IntradayTrend } from "@/utils/realtimeDataSources";
import type { ColumnDef, ColumnRenderer, WatchlistRow } from "./columnDefs";
import { bondNumberText, bondYtmClass } from "./bondFormats";
// #2651：走势列 title 口径（含 `--` 无数据分支），纯函数便于单测
import { resolveSparklineTitle } from "./sparklineTitle";
// #2503：关联列的分组 / 措辞整形（纯模块，不牵动本文件的组件依赖链）
import {
  buildLinkTip,
  groupLinks,
  linkBadgeText,
  type WatchlistLinkItem
} from "./linkGroups";
// renderer DOM 不携带页面 scoped 属性，配套样式必须随渲染器走（见 css 文件头注释）
import "./columnRenderers.css";

/** 实时估值项（`useRealtimeQuotes.getValuationItem` 返回结构的子集） */
export interface ValuationItem {
  currentPrice?: number;
  changePct?: number;
  /**
   * 引擎按 `costPrice × quantity` 算出的盈亏（#1104「预估」副行直接用，不在此重算）。
   *
   * 引擎已把它取整到分位（`valuationEngine.ts` 收尾的 Math.round），
   * 且 `costPrice` / `quantity` 由 `useWatchlistValuation.getHoldings` 从
   * `holding_cost_price` / `holding_quantity` 注入 —— 与「持仓收益」列同源。
   */
  pnl?: number;
  /** realtime＝真实行情；static＝引擎回退到后端静态价（那就是「已确认」口径本身） */
  source?: "realtime" | "static";
}

/** 派生值结果（组合计算列，由 index.vue 注入计算函数） */
export interface DerivedValue {
  /** 主数值（金额 / 收益），null 表示无数据 → 组件显示占位符（--） */
  value: number | null;
  /** 辅比例（%），null 表示不展示比例行（而非显示 0.00%） */
  ratio: number | null;
  /**
   * 确认态（仅当日盈亏列有意义）：
   * - `estimated`：用的是盘中估值（股票实时价 / 基金估算净值 GSZ）→ 挂「估」徽章；
   * - `confirmed`：用的是今日已确认价（股票收盘价 / 基金已公布净值）→ 不挂徽章；
   * - null：算不出 → 单元格渲染 `—`。
   */
  status?: "confirmed" | "estimated" | null;
}

/** 渲染上下文：承载页面级状态与方法（避免 renderer 直接耦合大组件） */
export interface RenderCtx {
  /** 是否开启实时估值 */
  realtimeEnabled: boolean;
  /** 取某 symbol 的实时估值项 */
  getValuationItem: (symbol: string) => ValuationItem | undefined;
  /** 全部标签（用于 product 列渲染 tag chips） */
  allTags: { id: number; name: string; color?: string }[];
  /**
   * 分组 id → 分组名（#993「所属分组」列）。
   * row.group_ids 只是 id 数组，名称映射属于页面级状态，故由 index.vue 注入，
   * renderer 不直接依赖 groups composable。
   */
  groupNames: Record<number, string>;
  /**
   * 派生计算列的取值函数（注入 index.vue / useWatchlistTable 的 addedReturnAmount 等）。
   *
   * ⚠️ `todayEstimate` 与 `yesterdayPnl` 必须是**两个** kind（2026-11-05 拆列）：
   * 前者只在实时行情有效时有值、盘中随轮询跳动；后者恒为已确认真实值。共用一个
   * kind 就会退回「拿昨天的值冒充今天」的老问题，而且编译期不会报错——只能靠
   * 类型与命名把这条边界钉死。
   */
  derived: (
    kind: "addedReturn" | "marketValue" | "todayEstimate" | "yesterdayPnl",
    row: WatchlistRow
  ) => DerivedValue;
  /** 打开标签编辑弹窗（product 列 add-tag 按钮） */
  openTagEditor: (row: WatchlistRow) => void;
  /**
   * 对比篮子动作文案（#1969）：加入对比 / 移出对比 / 对比已满 N 个；
   * 不可对比的品类（股票/可转债等）返回空串，操作列据此不渲染该菜单项。
   * 读取篮子状态时需保持响应式（在渲染期间调用，篮子变化会触发重渲染）。
   */
  compareActionLabel: (row: WatchlistRow) => string;
  /** 是否批量管理模式（true 时 actions 列显示 "-" 占位） */
  batchMode: boolean;
  /**
   * 是否处于「品类视图」（类型筛选命中单一品类，见 #1285）。
   * 用途：让产品列的分层信息行与**品类专属列**去重——例如基金经理的「所属公司」
   * 在经理品类视图已有独立列（`manager_company`），产品列就不该再重复显示一遍；
   * 混合视图没有该列，分层行仍需承担公司信息（否则经理行的公司无处可见）。
   */
  categoryView: boolean;
  /**
   * 当前 hover 行的 key（row.id ?? row.symbol，由 index.vue @cell-mouse-enter/leave 维护）。
   * 操作列/产品列是 fixed 列，EP 固定列独立 DOM，CSS :hover 无法跨表同步，
   * 因此行 hover 淡入必须由 JS 行 hover 状态驱动（见 design.md 行内操作交互规范）。
   *
   * ⚠️ 必须是**稳定 getter**，禁止改成直接读值（`hoveredRowKey: hoveredRowKey.value`）：
   * 直读会把 hover 状态烧进 renderCtx 的对象身份——每次 mouseenter/leave 都让 computed
   * 产出新对象，prop 身份变了，全表每个单元格（约「列数 × 行数」个）同步重渲染，
   * 实测表现为悬停操作列时整表抖动、滚动条闪烁。改成 getter 后 ctx 身份恒定，
   * 只有**在渲染里调用了本 getter 的产品列**才会订阅并重渲染（操作列只写不读，不重渲染）。
   * （Vue 3 函数式组件在自己的渲染 effect 里执行：渲染期间读到的响应式依赖才触发该组件更新。） */
  getHoveredRowKey: () => string | number | null;
  /** 手动设置 hover 行状态（fixed 列自身 hover 时自驱动，避免依赖主表 mouseenter） */
  setHoveredRowKey: (key: string | number | null) => void;
  /** 操作回调（actions 列） */
  actions: {
    togglePin: (row: WatchlistRow) => void;
    toggleFavorite: (row: WatchlistRow) => void;
    remove: (row: WatchlistRow) => void;
    openNotesEditor: (row: WatchlistRow) => void;
    /** 打开「加入分组」弹层（多分组管理，#1449）：勾选多个自定义分组 */
    addToGroup: (row: WatchlistRow) => void;
    /** 「问这个」（#1764）：带该行上下文跳账本精灵页预填提问 */
    askAbout: (row: WatchlistRow) => void;
    /** 「设置提醒」：打开速览抽屉并展开提醒区块（不另造第二个提醒抽屉，#1864） */
    openAlert: (row: WatchlistRow) => void;
    /** 加入 / 移出产品对比篮子（#1969）；不写自选、与自选互不影响 */
    toggleCompare: (row: WatchlistRow) => void;
    /** 「经理研究报告」（P6-3 #4196）：自选行直达对应经理报告页 */
    openManagerReport: (row: WatchlistRow) => void;
  };
  /** 近 N 日收盘价序列（sparkline 列，#990）：symbol → close 数组；无数据的 symbol 键缺省 */
  trends: Record<string, number[]>;
  /**
   * 当日分时（sparkline 列盘中态，#2640）：symbol → { points, prevClose }。
   * 缺省 = 无分时（未开实时 / 收盘后 / 场外基金 / 该码无分时），走势列回落 `trends`。
   */
  intraday: Record<string, IntradayTrend>;
}

/** 安全地从 row 取任意字段（WatchlistItem 无索引签名，需经 unknown 中转） */
function field(row: WatchlistRow, key: string): unknown {
  return (row as unknown as Record<string, unknown>)[key];
}

/** 取行的 asset_type（后端已归一为小写；历史行可能大写，统一 lower 兜底） */
function assetTypeOf(row: WatchlistRow): string {
  return (
    (field(row, "asset_type") as string | null | undefined) || ""
  ).toLowerCase();
}

/** 行是否为投顾组合/基金经理等组合类标的。
    判定与平台中文映射统一收口在 `@/constants/advisorPlatform`
    （「添加自选」弹窗同样消费，避免两份实现漂移）。 */
function isCompositeAsset(row: WatchlistRow): boolean {
  return isCompositeAssetType(assetTypeOf(row));
}

/**
 * 组装产品列第二行元信息，非组合类行返回空串不渲染：
 * - 基金经理：所属基金公司（后端 manager_company，如「易方达基金管理有限公司」）；
 *   **品类视图下返回空串**——该视图已有独立列 `manager_company`，此处重复渲染只会让
 *   同一信息出现两次（2026-09-11 用户反馈「公司跟名称挤在一格」后的去重处理）。
 * - 投顾组合：平台 · 主理人 · 策略类型
 * 经理行没有交易代码、组合行的平台码对用户无意义，识别信息全由本行承担。
 */
function compositeSubMeta(row: WatchlistRow, categoryView: boolean): string {
  if (assetTypeOf(row) === "manager") {
    if (categoryView) return "";
    return (field(row, "manager_company") as string | null | undefined) || "";
  }
  const platform = advisorPlatform(row);
  if (!platform) return "";
  return [
    getAdvisorPlatformLabel(platform),
    field(row, "advisor_host") as string | null | undefined,
    field(row, "advisor_strategy_type") as string | null | undefined
  ]
    .filter((v): v is string => Boolean(v))
    .join(" · ");
}

/** 投顾组合平台枚举（后端 AdvisorPortfolio 回查命中时下发 platform） */
function advisorPlatform(row: WatchlistRow): string {
  return (field(row, "advisor_platform") as string | null | undefined) || "";
}

/** 解析某列应显示的「基础静态值」与「实时覆盖值」 */
function resolveValue(
  row: WatchlistRow,
  def: ColumnDef,
  ctx: RenderCtx
): { staticVal: number; realtimeVal?: number; useRealtime: boolean } {
  const staticVal = Number(field(row, def.key)) || 0;
  if (def.realtimeField && ctx.realtimeEnabled) {
    const item = ctx.getValuationItem(row.symbol);
    if (item && typeof item[def.realtimeField] === "number") {
      return {
        staticVal,
        realtimeVal: item[def.realtimeField],
        useRealtime: true
      };
    }
  }
  return { staticVal, useRealtime: false };
}

// ---- 各 renderer 实现 ----

/**
 * 迷你走势图（#990）：纯 SVG 折线，无坐标轴/网格/背景。
 * - 颜色随涨跌：首尾比较，涨 --color-rise / 跌 --color-fall（禁止硬编码 hex）；
 * - 数据缺失（未回填/场外基金/新标的）降级显示 --，不影响行高与布局；
 * - 不逐格实例化 ECharts：40 行同屏 40 个图表实例必卡（issue #990 决策）。
 *
 * #2640 双态：有分时（`ctx.intraday`，仅「当前页 + 已开实时 + 盘中 + 场内」才有）
 * 就画当日分时，否则回落近 60 日收盘——**同一根折线换口径**，不新增列。
 * 分时的着色基准是**昨收**（`prevClose`）而非首点：当日分时的首点是 09:30 开盘价，
 * 拿它当基准会把「跳空高开」画成一条全绿的上行线，而用户要看的是「相对昨收赚没赚」。
 *
 * #2651：`title` 改由 `resolveSparklineTitle` 统一产出，`--` 降级分支同样带说明
 * （场外基金「无盘中估值分时」原先只在有折线时才说得出来）。
 */
const renderSparkline: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, ctx } = props;
  const intraday = ctx.intraday[row.symbol];
  // 少于 2 点画不出线（刚开盘 / 该码无分时），按「无分时」处理而不是画一个点
  const intradayPoints = intraday?.points.length ?? 0;
  const intradaySeries =
    intraday && intraday.points.length >= 2 ? intraday.points : null;
  const trendPoints = ctx.trends[row.symbol];
  const series = intradaySeries ?? trendPoints;
  // title 说明**这一格是什么口径**，`--` 的分支也必须带（#2651）：无数据的行最需要
  // 解释，而原先那句话写在「有折线」的分支里，场外基金的说明根本走不到。
  // 文案口径全部收敛在 sparklineTitle.ts（纯函数，可单测）。
  const title = resolveSparklineTitle({
    isOtc: field(row, "venue") === "OTC",
    intradayPoints,
    trendPoints: trendPoints?.length ?? 0
  });
  if (!series || series.length < 2) {
    return h(
      "span",
      { class: "text-xs", style: { color: "var(--text-tertiary)" }, title },
      "--"
    );
  }
  // 迷你走势尺寸：宽 72 / 高 22。
  // 演进：96×24（原始）→ 64×20（#1281 第一轮压榨，在 40px 行高里仍偏高偏扁）
  // → 72×22（#1281 第二轮，行高回到 54px 后按视觉比例回调，线条有呼吸但不抢主数据）
  const width = 72;
  const height = 22;
  const pad = 2;
  const min = Math.min(...series);
  const max = Math.max(...series);
  const range = max - min || 1; // 全平序列防除零
  const stepX = (width - pad * 2) / (series.length - 1);
  const points = series
    .map((v, i) => {
      const x = pad + i * stepX;
      const y = pad + (height - pad * 2) * (1 - (v - min) / range);
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const last = series[series.length - 1];
  const rising = intradaySeries
    ? last >= (intraday as IntradayTrend).prevClose
    : last >= series[0];
  const stroke = rising ? "var(--color-rise)" : "var(--color-fall)";
  const svg = h("svg", { width, height, viewBox: `0 0 ${width} ${height}` }, [
    h("polyline", {
      points,
      fill: "none",
      stroke,
      "stroke-width": 1.5,
      "stroke-linejoin": "round",
      "stroke-linecap": "round"
    })
  ]);

  return h("span", { title }, [svg]);
};

const renderDate: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
}> = props => {
  const v = field(props.row, props.def.key);
  return h("span", { class: "text-sm" }, v ? formatDate(String(v)) : "--");
};

const renderMoney: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const raw = field(props.row, props.def.key);
  if (props.def.props?.nullable && (raw === null || raw === undefined)) {
    return h(
      "span",
      { class: "text-sm", style: { color: "var(--text-tertiary)" } },
      "--"
    );
  }
  const { staticVal, realtimeVal, useRealtime } = resolveValue(
    props.row,
    props.def,
    props.ctx
  );
  const node = h(MoneyDisplay, {
    value: useRealtime ? realtimeVal! : staticVal,
    precision: pricePrecision(props.row.asset_type),
    size: "sm"
  });
  // 未命中实时通道时，静态价是「最近交易日收盘价 / 确认净值」（#1104）——
  // 盘中看到的就是上一交易日价格，用 title 标注数据日期，避免被当成盘中最新价。
  const asOf = useRealtime ? "" : String(field(props.row, "price_as_of") || "");
  if (!asOf) return node;
  return h(
    "span",
    { title: `数据日期 ${asOf}（最近交易日收盘价 / 确认净值）` },
    [node]
  );
};

const renderQty: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
}> = props => {
  const v = Number(field(props.row, props.def.key)) || 0;
  const unit = field(props.row, "venue") === "OTC" ? "份" : "股";
  return h(
    "span",
    { class: "font-mono text-sm" },
    v > 0 ? `${v} ${unit}` : "--"
  );
};

/**
 * 纯文本 / 枚举映射列（#993 新增候选列）。
 * - 常规字段：直接取 row[key] 转字符串；
 * - 「所属分组」列（key="groups"）特殊：row.group_ids 是 id 数组，需经
 *   ctx.groupNames 映射为分组名；多分组以「、」连接，超过 2 个折叠为「等 N 组」，
 *   完整名单由 title 承载（避免撑宽列、与 #1281 密度目标冲突）。
 * 空值统一降级为 --（与 date / qty renderer 同语言）。
 */
const renderText: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def, ctx } = props;
  if (def.key === "groups") {
    const ids = (row.group_ids ?? []) as number[];
    const names = ids
      .map(id => ctx.groupNames[id])
      .filter((n): n is string => Boolean(n));
    if (names.length === 0) {
      return h(
        "span",
        { class: "text-sm", style: { color: "var(--text-tertiary)" } },
        "--"
      );
    }
    const shown = names.slice(0, 2).join("、");
    return h(
      "span",
      { class: "text-sm", title: names.join("、") },
      names.length > 2 ? `${shown} 等 ${names.length} 组` : shown
    );
  }
  const v = field(row, def.key);
  return h(
    "span",
    { class: "text-sm" },
    v == null || v === "" ? "--" : String(v)
  );
};

/**
 * 取某行的「当日预估盈亏」（元）。拿不到真实行情时返回 `null`。
 *
 * 三个门槛缺一不可（#1104）：
 * 1. 实时估值已开启（`ctx.realtimeEnabled`）；
 * 2. 引擎**真的**拿到了实时行情（`source === "realtime"`）—— 引擎在行情不可达时会回退到
 *    后端静态价，那个值就是「已确认」口径本身，照原样显示会出现两行一模一样的数字；
 * 3. 有持仓、且成本价有效（`holding_cost_price > 0`）—— 成本价缺失时引擎算出的 `pnl`
 *    会退化成「市值全额」，是个看着很合理的巨值（与 `confirmedPnl` 的守卫同理）。
 *
 * 数值直接取引擎产出的 `item.pnl`，**不在此重算**：引擎的 costPrice / quantity 由
 * `useWatchlistValuation.getHoldings` 从 `holding_cost_price` / `holding_quantity` 注入，
 * 与「持仓收益」列同源；重算就是养第二份口径。
 */
function estimatePnlOfRow(row: WatchlistRow, ctx: RenderCtx): number | null {
  if (!ctx.realtimeEnabled) return null;
  if ((Number(field(row, "holding_quantity")) || 0) <= 0) return null;
  if ((Number(field(row, "holding_cost_price")) || 0) <= 0) return null;
  const item = ctx.getValuationItem(row.symbol);
  if (!item || item.source !== "realtime") return null;
  return typeof item.pnl === "number" ? item.pnl : null;
}

const renderMoneyRatio: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def, ctx } = props;
  // 派生列（持仓市值 / 添加后涨幅）：直接取注入的计算结果，布局为
  // 「金额在上、比例在下」两行（MoneyWithRatio 默认态）。
  // #1281 曾为压行高改为金额与比例同行内联，实测两个数字并排削弱主次、
  // 列内挤成一团（且把金额的「+」号也带了出来），用户明确不接受，故：
  // ① 布局回退为默认双行；② 金额展示参数恢复 #995 重构前的原模板语义（见
  //  pre-#995 index.vue）——市值不带正负号、占比中性色；添加后收益不带货币符号。
  if (def.derived) {
    const d = ctx.derived(def.derived, row);
    const isMarketValue = def.derived === "marketValue";
    // 「当日盈亏」仅估值态挂「估」徽章：已确认真实值 / 无值不挂。
    const showEstimateBadge =
      def.derived === "todayEstimate" &&
      d.status === "estimated" &&
      (d.value != null || d.ratio != null);

    const money = h(
      MoneyWithRatio,
      {
        value: d.value,
        ratio: d.ratio,
        moneySize: "sm",
        // 持仓市值：金额是余额不是涨跌 → 不带 +/- 号、保留 ¥ 符号
        // 添加后收益 / 当日盈亏 / 昨日盈亏：都是真盈亏 → 带 +/- 号、不带 ¥
        showSign: !isMarketValue,
        showCurrency: isMarketValue,
        // 「持仓市值」的比例是市值占比（恒为正的仓位权重），非涨跌语义：必须中性色，
        // 且不带 +/- 号（showRatioSign 默认 true 会让 RiseFallText 拼出无意义的「+」，#2209）；
        // 「添加后涨幅」「当日盈亏」「昨日盈亏」的 % 是真涨跌，保留符号与默认涨红跌绿
        // （components.md MoneyWithRatio：占比等非涨跌语义 ratioAutoColor=false）
        ratioAutoColor: !isMarketValue,
        showRatioSign: !isMarketValue
      },
      showEstimateBadge
        ? {
            // 「估」徽章作为前缀渲染在金额数字之前（与金额同行，不再独占一行）；
            // 仅估值态挂（已确认真实值 / 无值不挂），复用 ValuationSourceBadge(status="estimated")，
            // 免责 tooltip 走 ESTIMATE_DISCLAIMER 单一出口。
            prefix: () =>
              h(
                ElTooltip,
                { content: ESTIMATE_DISCLAIMER, placement: "top" },
                {
                  default: () =>
                    h(ValuationSourceBadge, {
                      status: "estimated",
                      tip: ESTIMATE_DISCLAIMER,
                      size: "sm"
                    })
                }
              )
          }
        : {}
    );

    return money;
  }
  // 直接字段列（持仓收益）：value=def.key, ratio=props.ratioKey
  const value = Number(field(row, def.key)) || 0;
  const ratioKey = (def.props?.ratioKey as string) || "change_pct";
  const ratio = Number(field(row, ratioKey)) || 0;
  const hasPosition = (Number(field(row, "holding_quantity")) || 0) > 0;
  const money = h(MoneyWithRatio, {
    value: hasPosition ? value : null,
    ratio: hasPosition ? ratio : null,
    moneySize: "sm",
    showSign: true,
    showCurrency: false
  });

  // #1104：追加「估」副行。用列定义上的声明式开关（`props.estimatePnl`）而不是硬编码
  // `def.key === "holding_pnl"`，与 `realtimeField` / `derived` 同一手法：列能力写进列定义。
  if (!def.props?.estimatePnl) return money;

  const estimated = estimatePnlOfRow(row, ctx);
  // 拿不到真实行情 → 保持原样，**不复述提示**：自选页是高密度表格，逐行写
  // 「未开启实时估值」等于整列复读机；开关与状态在汇总条（WatchlistSummaryBar）上本来就有。
  if (estimated == null) return money;

  return h("div", { class: "watchlist-pnl-dual" }, [
    money,
    h(PnlEstimateLine, { estimated })
  ]);
};

const renderProduct: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const row = props.row;
  const ctx = props.ctx;

  /** 行是否可编辑：真实产品行（有 symbol）即允许显示「＋ 标签」入口；
     聚合/虚拟行（无 symbol 也无 id）不渲染，避免死按钮。
     注：此前仅用 row.id != null，但部分真实产品（草稿态 / 尚未落库 id）id 为 null
     仍应可加标签——放宽到 symbol 维度（2026-09-05 修复「有的行不显示 +标签」）。 */
  const editable = row.id != null || row.symbol != null;

  // 正常 product 列：两行紧凑布局 —— 第一行名称，第二行 代码 / 类型 / 标签文字 chips / 「＋ 标签」。
  // 演进（issue #1281 三轮）：
  //   ① 三行式（名称 / 代码+类型 / 标签 chips）→ 行高约 78px，一屏仅 3 行，信息量不足；
  //   ② 单行压扁式（名称+代码+类型+标签同行）→ 行高 40px，但长名称被挤成两三个字、不可读；
  //   ③ 两行紧凑 + 标签文字 chips → 行高 56px，名称完整可读、标签「见字」且可点击编辑，
  //      行数约为 ① 的 1.4 倍，是密度与可读性的平衡点（参考 jigu 自选表主列布局）。
  const tagIds = Array.isArray(row.tag_ids) ? row.tag_ids : [];
  // 与模板 findTagColor/findTagName(allTags, tagId) 语义等价的内联查找；
  // 找不到时 name 回退空串、color 回退中性 --text-tertiary
  // （design.md「数据色例外」：分组/标签色为用户数据，非设计令牌，缺失回退中性 token）
  const tagColor = (tagId: number) =>
    ctx.allTags.find(t => t.id === tagId)?.color || "var(--text-tertiary)";
  const tagName = (tagId: number) =>
    ctx.allTags.find(t => t.id === tagId)?.name || "";
  // 行 hover 状态（add-tag 按钮在 fixed:left 产品列内，:hover 无法跨固定列 DOM 同步，需 JS 状态驱动）；
  // 容器自身绑定 mouseenter/leave 自驱动，鼠标直接悬停产品列时也能亮起 add-tag 按钮。
  // 经稳定 getter 读取（见 RenderCtx.getHoveredRowKey 注释）：hover 变化只重渲染本列，
  // 不再牵动全表单元格。
  const hoveredKey = ctx.getHoveredRowKey();
  const isRowHovered =
    hoveredKey != null && hoveredKey === (row.id ?? row.symbol);
  const rowKey = row.id ?? row.symbol;
  /** 标签 chips 转成 OverflowChips 的输入（保留用户数据色与可编辑性） */
  const overflowChips: OverflowChip[] = tagIds.flatMap(tagId => {
    const color = tagColor(tagId);
    const name = tagName(tagId);
    if (!name) return []; // 标签已删但行上仍有残留 id：不渲染空 chip
    return [
      {
        key: String(tagId),
        label: name,
        color: color.startsWith("#") ? color : undefined,
        clickable: !!editable
      }
    ];
  });

  /** 打开标签编辑弹窗（chip 点击 / 「+ 标签」按钮共用） */
  const openTagEditor = (e: Event) => {
    e.stopPropagation();
    ctx.openTagEditor(row);
  };

  /** 当前行的备注文本（空串＝未填写）——用于行内入口的「有无内容」状态 */
  const noteText = (field(row, "notes") as string) || "";
  /** 打开备注编辑弹窗（#1285）：与备注列共用同一 renderer action，不依赖备注列是否可见 */
  const openNotesEntry = (e: Event) => {
    e.stopPropagation();
    ctx.actions.openNotesEditor(row);
  };

  return h(
    "div",
    {
      class: ["product-row", { "is-row-hovered": isRowHovered }],
      onMouseenter: () => ctx.setHoveredRowKey(rowKey),
      onMouseleave: () => ctx.setHoveredRowKey(null)
    },
    [
      // 标签 chips / 「+ 标签」按钮经 #meta 插槽注入产品列第二行（与代码、类型同一弱化小字行）。
      // 标签必须「见字」——纯色点只剩色块没有语义，用户明确不接受（#1281 第二轮）；
      // chip 以标签数据色作底纹与描边、中性文字保可读，点击即编辑（hover 有反馈）。
      h(
        ProductDisplay,
        {
          compact: true,
          name: (field(row, "display_name") as string) || row.symbol,
          symbol: row.symbol,
          typeLabel: (field(row, "type_label") as string) || "",
          // 市场徽标（源 CNB #1684 四轮）：自选是**跨市场混排**的表（A 股 / 港股 /
          // 美股 / 场外基金同屏），6 位裸码分不出是股票还是场外基金 ⇒ 判据成立。
          // 取值走唯一实现 `@/utils/marketBadge`，不在 renderer 里再写一份推断。
          badge: marketBadgeOf({
            symbol: row.symbol,
            market: field(row, "market") as string | null,
            asset_type: assetTypeOf(row),
            venue: field(row, "venue") as string | null
          }),
          // 组合类标的的分层信息（经理→所属公司；投顾→平台 · 主理人 · 策略）独立成行，
          // 避免与代码/类型/标签挤一行（用户 2026-09-09 拍板）。
          // 品类视图下与品类专属列去重（经理的「所属公司」有独立列时此处不再渲染）
          subMeta: compositeSubMeta(row, ctx.categoryView),
          // 组合类标的（投顾组合 ZHxxxx/CSIxxxx、基金经理 MGR_<mgr_code>）的编码对用户
          // 无意义：整段不渲染，识别信息由分层行承担；股票/ETF/指数等保留 `# 代码`。
          // 判定用 asset_type 而非 advisor_platform——经理行没有 AdvisorPortfolio 记录，
          // 只认 platform 会漏掉经理（2026-09-10 用户反馈）。
          showCode: !isCompositeAsset(row)
        },
        {
          meta: () => [
            h(OverflowChips, {
              chips: overflowChips,
              max: 2,
              onChipClick: () => openTagEditor(new Event("click"))
            }),
            // 「+ 标签」文字入口：所有真实产品行（有 symbol）均显示，hover/聚焦才显现；
            // 虚拟持仓聚合行（symbol=null）不渲染，避免无意义的入口；
            // 无 id 的真实产品行（如草稿记录）点击时由 ctx.openTagEditor 统一给出提示
            // （见 useWatchlistData.openTagEditor，避免此前 disabled 圆圈「死按钮」观感问题）。
            ...(row.symbol != null
              ? [
                  h(
                    "span",
                    {
                      class: "add-tag-btn",
                      role: "button",
                      tabIndex: 0,
                      title: "添加/编辑标签",
                      onClick: openTagEditor,
                      onKeydown: (e: KeyboardEvent) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          openTagEditor(e);
                        }
                      }
                    },
                    "＋ 标签"
                  ),
                  // 「备注」入口（#1285）：**不依赖备注列是否可见**——把编辑入口内联到产品列第二行，
                  // 与「＋ 标签」同一交互语言（hover 浮现、整行有内容时提示）；已填写时以品牌色
                  // 「备注」提示「此处有内容」。避免用户必须先在列设置里开启备注列才能编辑。
                  h(
                    "span",
                    {
                      class: ["add-note-btn", { "has-note": !!noteText }],
                      role: "button",
                      tabIndex: 0,
                      title: noteText ? "编辑备注" : "添加备注",
                      onClick: openNotesEntry,
                      onKeydown: (e: KeyboardEvent) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          openNotesEntry(e);
                        }
                      }
                    },
                    noteText ? "备注" : "＋ 备注"
                  )
                ]
              : [])
          ]
        }
      )
    ]
  );
};

const renderActions: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const row = props.row;
  const ctx = props.ctx;
  // 批量管理模式：显示 "-" 占位（对齐 index.vue 原模板）
  if (ctx.batchMode) {
    return h(
      "span",
      { class: "text-xs", style: { color: "var(--text-tertiary)" } },
      "-"
    );
  }
  const a = ctx.actions;
  const compareLabel = ctx.compareActionLabel(row);
  // 操作列（fixed:right）= **两个常驻按钮 + 一个 ··· 菜单**（2026-11-02 收敛，方案 B）。
  //
  // 为什么常驻的是「置顶 / 特别关注」：这两个是**状态型**操作——当前值必须一眼可见
  // （实心图钉 / 暖橙实心星），收进菜单就等于丢掉状态展示；而「加入分组 / 问这个 / 移除」
  // 是一次性动作，收进菜单不损失任何信息，还换回 52px 列宽。
  //
  // 显隐仍是「常驻 45% 弱显 + 行 hover 全亮」（见 WatchlistTableSection.vue 的 opacity 规则）。
  // 不做纯 hover 隐藏：操作列是 fixed 列、EP 固定列独立 DOM，`:hover` 无法跨列同步，
  // 历史上出现过「有的行 hover 不出现」（见 columnDefs.ts 操作列注释），最终回退成弱显。
  // hoveredRowKey 仍由本列 mouseenter/leave 写入，用于联动 product 列按钮高亮。
  // 状态用图标颜色表达：已置顶 = 品牌色实心图钉；已关注 = 暖橙实心星。
  // 操作列可编辑判据（#3855）：有自选行（id）或带业务键（metadata_identity）都能改元数据；
  // 只有「既无 id 又无业务键」的草稿行才不可编辑。
  const editable = row.id != null || row.metadata_identity != null;
  /**
   * 是否存在可移除的**自选记录**（#3855 解耦后的移除判据）。
   * 「移除自选」删的是 watchlist 表记录，与 positions 表的持仓物理隔离——
   * 故有自选 id 的行（含派生 status=HOLDING 的持仓标的）均可移除自选，
   * 持仓不受影响；无 id 的纯持仓虚拟行本就不是自选，没有「移除自选」可做，
   * 直接隐藏该菜单项（而非禁用报错）。弹窗默认范围由 useWatchlistRowActions
   * 按当前是否自定义分组分流。
   */
  const hasWatchlistRow = row.id != null;
  const tooltipBtn = (
    tip: string,
    icon: string,
    iconColor: string | undefined,
    disabled: boolean,
    onClick: (e: Event) => void
  ) =>
    h(
      ElTooltip,
      { content: tip, placement: "top" },
      {
        default: () =>
          h(
            ElButton,
            {
              circle: true,
              size: "small",
              disabled,
              // 图标按钮没有文本可作可访问名：aria-label 与 tooltip 同源（#1764 验收「键盘可达」）
              "aria-label": tip,
              onClick
            },
            () => [
              h(IconifyIconOffline, {
                icon,
                style: iconColor ? { color: iconColor } : undefined
              })
            ]
          )
      }
    );

  /**
   * 菜单项：图标 + 文案，command 由外层 ElDropdown 统一分发。
   * danger 用独立 class 而非 inline style —— popper teleport 到 body，
   * columnRenderers.css 里以 .el-table 前缀的选择器对它无效，只能靠自有类名命中。
   */
  const menuItem = (
    command: string,
    icon: string,
    label: string,
    opts?: { danger?: boolean; divided?: boolean; disabled?: boolean }
  ) =>
    h(
      ElDropdownItem,
      {
        command,
        disabled: opts?.disabled,
        divided: opts?.divided,
        class: opts?.danger ? "watchlist-actions-menu__danger" : undefined
      },
      () => [
        h(IconifyIconOffline, {
          icon,
          class: "watchlist-actions-menu__icon"
        }),
        h("span", label)
      ]
    );

  return h(
    "div",
    {
      class: "flex items-center justify-center gap-1",
      onMouseenter: () => ctx.setHoveredRowKey(row.id ?? row.symbol),
      onMouseleave: () => ctx.setHoveredRowKey(null)
    },
    [
      // ① 置顶（状态型：实心图钉 = 已钉，品牌色）
      tooltipBtn(
        row.is_pinned ? "取消置顶" : "置顶",
        row.is_pinned ? "mdi:pin" : "mdi:pin-outline",
        row.is_pinned ? "var(--brand-700)" : undefined,
        !editable,
        (e: Event) => {
          e.stopPropagation();
          a.togglePin(row);
        }
      ),
      // ② 特别关注（状态型：暖橙实心星 = 已关注）
      tooltipBtn(
        row.favorite ? "取消特别关注" : "特别关注",
        row.favorite ? "ep:star-filled" : "ep:star",
        row.favorite ? "var(--temp-warm)" : undefined,
        !editable,
        (e: Event) => {
          e.stopPropagation();
          a.toggleFavorite(row);
        }
      ),
      // ③ ··· 低频动作菜单：加入分组 / 问这个 / —— / 移除（danger 隔离置底）
      h(
        ElDropdown,
        {
          trigger: "click",
          placement: "bottom-end",
          disabled: !editable,
          // 菜单 popper teleport 到 body，点击不在行 DOM 内，故不会触发「点行开抽屉」
          onCommand: (command: string) => {
            if (command === "addToGroup") a.addToGroup(row);
            else if (command === "askAbout") a.askAbout(row);
            else if (command === "openAlert") a.openAlert(row);
            else if (command === "toggleCompare") a.toggleCompare(row);
            else if (command === "openManagerReport") a.openManagerReport(row);
            else if (command === "remove") a.remove(row);
          }
        },
        {
          default: () =>
            h(
              ElButton,
              {
                circle: true,
                size: "small",
                "aria-label": "更多操作",
                "aria-haspopup": "menu"
              },
              () => [h(IconifyIconOffline, { icon: "ep:more-filled" })]
            ),
          dropdown: () =>
            h(ElDropdownMenu, null, () => [
              menuItem("addToGroup", "ep:folder-add", "加入分组"),
              menuItem("openAlert", "ep:bell", "设置提醒"),
              ...(compareLabel
                ? [menuItem("toggleCompare", "ep:data-analysis", compareLabel)]
                : []),
              menuItem("askAbout", "ep:chat-dot-square", "问这个"),
              // P6-3 #4196：自选行直达对应基金经理研究报告（经理行取自身，基金行取现任经理）
              ...(resolveReportMgrCode(row)
                ? [menuItem("openManagerReport", "ep:document", "经理研究报告")]
                : []),
              // 无自选 id 的纯持仓虚拟行本就不是自选，隐藏「移除自选」（而非禁用报错）
              ...(hasWatchlistRow
                ? [
                    menuItem("remove", "ep:delete", "移除自选", {
                      danger: true,
                      divided: true
                    })
                  ]
                : [])
            ])
        }
      )
    ]
  );
};

/**
 * 投资笔记（#1285）：展示备注文本（或「＋ 备注」占位），点击打开编辑弹窗。
 * 与 add-tag 同语言：未填写时弱化入口，已填写时整格可点编辑；
 * 文本超长由 el-table 列的省略（title 看全文）或 CSS ellipsis 处理。
 */
const renderNotes: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const note = (field(props.row, "notes") as string) || "";
  const open = (e: Event) => {
    e.stopPropagation();
    props.ctx.actions.openNotesEditor(props.row);
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      open(e);
    }
  };
  if (!note) {
    return h(
      "span",
      {
        class: "add-note-btn",
        role: "button",
        tabIndex: 0,
        title: "添加备注",
        onClick: open,
        onKeydown: onKey
      },
      "＋ 备注"
    );
  }
  return h(
    "span",
    {
      class: "note-cell",
      role: "button",
      tabIndex: 0,
      title: note,
      onClick: open,
      onKeydown: onKey
    },
    note
  );
};

/**
 * 可转债条款列（#1285 消费侧 / #1393）。
 *
 * 一个 renderer 覆盖 7 列（按 def.key 分派）：溢价率 / 强赎状态 / 剩余年限 / 评级 /
 * 正股PB / YTM / 下修历史三列（次数 / 最近下修日 / 下修底价，#2585）。
 * 数据缺席（表未落库 / 非转债）统一渲染 `—`，不用 0 兜底（0 溢价率是真实值）。
 * 剩余年限由 `bond_maturity_date` 现算，避免为展示多存一个口径字段。
 */
const renderBond: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def } = props;
  const dash = () => h("span", { class: "bond-empty" }, "—");

  if (def.key === "bond_premium_rate") {
    const v = field(row, "bond_premium_rate") as number | null | undefined;
    if (v == null) return dash();
    return h("span", { class: "bond-num" }, `${v.toFixed(2)}%`);
  }

  if (def.key === "bond_redeem") {
    const status = (field(row, "bond_redeem_status") as string) || "";
    const count = field(row, "bond_redeem_count") as number | null | undefined;
    const required = field(row, "bond_redeem_required") as
      number | null | undefined;
    if (!status && count == null) return dash();
    const progress =
      count != null && required != null ? `${count}/${required}` : "";
    const text = [status, progress].filter(Boolean).join(" ");
    // 「公告不强赎」属利好/中性，不着警示色；其余含「强赎」的状态高亮
    const urgent = status.includes("强赎") && !status.includes("不");
    return h(
      "span",
      { class: ["bond-redeem", { "is-urgent": urgent }], title: text },
      text
    );
  }

  if (def.key === "bond_remain_years") {
    const maturity = (field(row, "bond_maturity_date") as string) || "";
    if (!maturity) return dash();
    const ts = Date.parse(maturity);
    if (Number.isNaN(ts)) return dash();
    const years = (ts - Date.now()) / 86400000 / 365.25;
    return h(
      "span",
      { class: "bond-num", title: `到期日 ${maturity}` },
      `${years.toFixed(2)} 年`
    );
  }

  if (def.key === "bond_rating") {
    const rating = (field(row, "bond_rating") as string) || "";
    return rating ? h("span", { class: "bond-rating" }, rating) : dash();
  }

  if (def.key === "bond_stock_pb") {
    const v = field(row, "bond_stock_pb") as number | null | undefined;
    // 负 PB（净资产为负）是真实值，**不能当缺值处理**；0 也是真实值
    return h(
      "span",
      { class: "bond-num", title: "正股市净率（东财）" },
      bondNumberText(v)
    );
  }

  if (def.key === "bond_ytm") {
    const v = field(row, "bond_ytm") as number | null | undefined;
    // 口径 = 单利年化持有到期总回报（同集思录）。**深度价内债后端不出此值**
    // （持有到期不成立，算出来是 -500% 这类无意义数），此处只渲染真值。
    const cls = bondYtmClass(v);
    return h(
      "span",
      {
        class: cls ? ["bond-num", cls] : "bond-num",
        title: "到期税前收益（单利年化持有到期总回报，自算）"
      },
      bondNumberText(v, "%")
    );
  }

  // ── 下修历史三列（#2585 PR2）──
  // 未落库（job 未抓过）与确无下修记录后端均不出值 → `—`；不用 0 兜底，
  // 避免「确有下修但尚未抓取」与「抓过确认为 0」两种口径在前端混淆。
  if (def.key === "bond_adjust_count") {
    const v = field(row, "bond_adjust_count") as number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      {
        class: "bond-num",
        title: "历史下修次数（下修决议经股东大会，按次落库）"
      },
      `${v} 次`
    );
  }

  if (def.key === "bond_last_adjust_date") {
    const v = field(row, "bond_last_adjust_date") as string | null | undefined;
    if (!v) return dash();
    return h(
      "span",
      { class: "bond-num", title: "最近一次下修的股东大会日（下修决议日）" },
      v
    );
  }

  if (def.key === "bond_adjust_floor_price") {
    const v = field(row, "bond_adjust_floor_price") as
      number | null | undefined;
    return h(
      "span",
      {
        class: "bond-num",
        title: "最近一次下修的底价（元）——随每股净资产逐次变化，非固定条款"
      },
      bondNumberText(v)
    );
  }

  // ── 品类视图补充列（#4022）──
  if (def.key === "bond_price") {
    const v = field(row, "bond_price") as number | null | undefined;
    return h(
      "span",
      { class: "bond-num", title: "转债价格（元）" },
      bondNumberText(v)
    );
  }

  if (def.key === "bond_double_low") {
    const v = field(row, "bond_double_low") as number | null | undefined;
    return h(
      "span",
      {
        class: "bond-num",
        title: "双低 = 转债价格 + 转股溢价率（%）；越低越便宜，任一缺失不出值"
      },
      bondNumberText(v)
    );
  }

  if (def.key === "bond_convert_value") {
    const v = field(row, "bond_convert_value") as number | null | undefined;
    return h(
      "span",
      { class: "bond-num", title: "转股价值（元）" },
      bondNumberText(v)
    );
  }

  if (def.key === "bond_remain_size") {
    const v = field(row, "bond_remain_size") as number | null | undefined;
    return h(
      "span",
      { class: "bond-num", title: "剩余规模（亿元）" },
      bondNumberText(v, " 亿")
    );
  }

  if (def.key === "bond_stock_name") {
    const v = field(row, "bond_stock_name") as string | null | undefined;
    return v ? h("span", { class: "text-sm", title: `正股：${v}` }, v) : dash();
  }

  return dash();
};

/**
 * 指数估值列（#1285 消费侧「指数」品类 / #1394）：市盈率 / 股息率。
 *
 * 口径透明：估值日期挂在 title（「截至 YYYY-MM-DD」）——官方文件只下发近约 20 个
 * 交易日，展示时点必须让用户看得见，避免误以为是实时值。
 */
const renderIndexVal: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def } = props;
  const asOf = (field(row, "index_valuation_date") as string) || "";
  const title = asOf ? `截至 ${asOf}` : undefined;
  const dash = () => h("span", { class: "index-val-empty" }, "—");

  if (def.key === "index_pe") {
    const v = field(row, "index_pe") as number | null | undefined;
    if (v == null) return dash();
    return h("span", { class: "index-val", title }, v.toFixed(2));
  }

  if (def.key === "index_dividend_yield") {
    const v = field(row, "index_dividend_yield") as number | null | undefined;
    if (v == null) return dash();
    return h("span", { class: "index-val", title }, `${v.toFixed(2)}%`);
  }

  return dash();
};

/**
 * 基金最大回撤列（#1285 消费侧「基金」品类 / 设计 §3.10）。
 *
 * §3.10 要求「存口径元数据，不只存数字」：tooltip 必须交代 窗口 / 频率 / 复权口径 /
 * 截至日，否则同一列在不同基金间不可比。本期口径 = 近 3 年固定窗口 · 日频 · 累计净值。
 * 数据不足（`basis=insufficient`）时显示 `—` 并在 title 说明原因，避免「看不出为什么空」。
 * 配色刻意用中性色：回撤是风险指标，套用涨红跌绿会被误读成「今天跌了」。
 */
const renderDrawdown: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const v = field(props.row, "fund_max_drawdown") as number | null | undefined;
  const basis = (field(props.row, "fund_max_drawdown_basis") as string) || "";
  const win = (field(props.row, "fund_max_drawdown_window") as string) || "";
  const asOf = (field(props.row, "fund_max_drawdown_as_of") as string) || "";

  if (v == null) {
    const tip =
      basis === "insufficient"
        ? "数据不足（近 3 年净值点少于 60 个）"
        : undefined;
    return h("span", { class: "dd-empty", title: tip }, "—");
  }

  const tip = [
    `口径：${win || "固定窗口"}`,
    "日频",
    "累计净值（分红不再投）",
    asOf ? `截至 ${asOf}` : ""
  ]
    .filter(Boolean)
    .join(" · ");
  return h("span", { class: "dd-val", title: tip }, `${v.toFixed(2)}%`);
};

/**
 * 跨渠道关联入口（#1285 设计 §3.8「数量标记 + 浮层」）。
 *
 * 数量角标 + hover 浮层列出关联标的全名；数据来自后端 `channel_links`
 *（index_etf 指数↔场内 ETF、etf_feeder 场内 ETF↔场外联接）。
 * #2503：浮层从平铺一句改为**按 link_type 分区块**——此前场内 ETF 与场外联接
 * 混在一句里，看不出「哪些能场内买、哪些只能场外申购」，而这两类恰恰是用户
 * 需要区分的信息（同一暴露的不同购买渠道）。
 * 无关联渲染 `—`——不用「0 个」，与全表「无数据一律 —」的约定保持一致。
 *
 * 分组与文案整形在 `./linkGroups`（纯模块，可独立于本文件的组件依赖被测）；
 * 这里只负责把它们包进 ElTooltip。
 */
const renderLinks: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const links =
    (field(props.row, "links") as WatchlistLinkItem[] | undefined) ?? [];
  const groups = groupLinks(links, assetTypeOf(props.row));
  // 无关联（或分组后为空）一律降级 `—`：宁可少显示，也不给一个空浮层
  if (!groups.length) return h("span", { class: "link-empty" }, "—");

  // 浮层走 content slot（VNode）而不是 props 字符串：分组是结构化的，
  // 拼成字符串会丢失区块边界。showAfter 稍延迟，避免鼠标掠过整列时浮层乱闪。
  return h(
    ElTooltip,
    { placement: "top", showAfter: 120, effect: "dark" },
    {
      default: () =>
        h(
          "span",
          { class: "link-badge" },
          linkBadgeText(groups, assetTypeOf(props.row))
        ),
      content: () => buildLinkTip(groups)
    }
  );
};

/**
 * 投顾组合品类差异化指标列（#1392）。
 *
 * 一个 renderer 覆盖 10 列（按 def.key 分派）：区间收益（近1周/月/年/今年以来/成立以来）、
 * 最大回撤、超额收益、业绩基准、持仓基金数、持仓集中度（HHI）。
 * 数据缺席（advisor 未落库 / API 未提供）统一渲染 `—`，不用 0 兜底。
 * - 收益类（return_ 等区间收益列 / excess_return）：套用 RiseFallText 涨红跌绿；
 * - 最大回撤：风险指标，刻意中性色（避免被误读成「今天跌了」），title 交代口径；
 * - 集中度：HHI = Σ(占比%²)，越高越集中，title 解释口径。
 */
const RENDERER_ADVISOR_RETURNS = new Set([
  // #1468 且慢补充区间（与后端 _ADVISOR_METRIC_KEYS 对齐）
  "return_1d",
  "return_1w",
  "return_1m",
  "return_1q",
  "return_6m",
  "return_1y",
  "return_ytd",
  "return_since_incep",
  "excess_return"
]);

/** 只放行 http(s) 链接：后端落库的是外部站点的 url，防 javascript: 之类的注入 */
function safeExternalUrl(raw: unknown): string | null {
  if (typeof raw !== "string" || !raw) return null;
  try {
    const u = new URL(raw);
    return u.protocol === "http:" || u.protocol === "https:" ? raw : null;
  } catch {
    return null;
  }
}
const renderAdvisor: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def } = props;
  const v = field(row, def.key);
  const dash = () =>
    h(
      "span",
      { class: "text-sm", style: { color: "var(--text-tertiary)" } },
      "—"
    );
  if (v == null || v === "") return dash();

  if (def.key === "max_drawdown") {
    return h(
      "span",
      {
        class: "dd-val",
        title: "最大回撤(%)：API 未直接提供时为空（待补算）"
      },
      `${Number(v).toFixed(2)}%`
    );
  }
  if (def.key === "advisor_concentration") {
    return h(
      "span",
      {
        class: "text-sm",
        title: "持仓集中度 HHI = Σ(占比%²)，越高越集中"
      },
      `${Number(v).toFixed(1)}`
    );
  }
  if (def.key === "advisor_holding_count") {
    return h("span", { class: "text-sm" }, `${v}`);
  }
  if (def.key === "advisor_benchmark") {
    return h("span", { class: "text-sm", title: "业绩比较基准" }, String(v));
  }
  // ── #1468 且慢组合补充列 ──
  if (def.key === "volatility") {
    return h(
      "span",
      {
        class: "text-sm",
        title: "年化波动率(%)：衡量组合净值波动幅度，越低越平稳"
      },
      `${Number(v).toFixed(2)}%`
    );
  }
  if (def.key === "sharpe_ratio") {
    return h(
      "span",
      {
        class: "text-sm",
        title: "夏普比率：每承担一单位波动换取的超额收益，越高越好"
      },
      Number(v).toFixed(2)
    );
  }
  if (def.key === "advisor_nav") {
    // 净值日期并入 title，不单独开列（口径透明：让用户知道这是哪天的净值）
    const navDate = field(row, "advisor_nav_date") as string | null | undefined;
    return h(
      "span",
      {
        class: "text-sm",
        title: navDate ? `组合净值（截至 ${navDate}）` : "组合最新净值"
      },
      Number(v).toFixed(4)
    );
  }
  if (def.key === "advisor_allocation_label") {
    const raw = field(row, "advisor_allocation") as string | null | undefined;
    return h(
      "span",
      {
        class: "text-sm",
        title: raw ? `配置目标：${String(v)}（${raw}）` : "配置目标"
      },
      String(v)
    );
  }
  if (def.key === "advisor_product_type") {
    return h("span", { class: "text-sm", title: "产品类型" }, String(v));
  }
  if (def.key === "advisor_strategy_summary") {
    return h(
      "span",
      { class: "text-sm ellipsis-cell", title: String(v) },
      String(v)
    );
  }
  if (def.key === "advisor_source_url") {
    const url = safeExternalUrl(v);
    if (!url) return dash();
    return h(
      "a",
      {
        class: "text-sm advisor-source-link",
        href: url,
        target: "_blank",
        rel: "noopener noreferrer",
        // 阻止冒泡：表格行点击会打开详情抽屉，点链接不应触发
        onClick: (e: MouseEvent) => e.stopPropagation()
      },
      "查看"
    );
  }
  if (RENDERER_ADVISOR_RETURNS.has(def.key)) {
    return h(RiseFallText, { value: Number(v), size: "sm" });
  }
  return dash();
};

/** 把带符号 / 百分号的展示文本（如 "+297.54%"）解析回数值，供 RiseFallText 着色 */
function parseDisplayPercent(raw: unknown): number | null {
  if (typeof raw !== "string") return null;
  const n = Number(raw.replace(/[%+\s]/g, ""));
  return Number.isFinite(n) ? n : null;
}

/**
 * 基金经理品类指标列（#4022）：综合评分 / 从业年限 / 任职年化 / 在管规模 /
 * 最佳回报 / 代表作 / 在管基金数。缺失统一 `—`（不用 0 兜底）。
 *
 * 口径：
 * - 综合评分 = 华泰 htbr `overall.percent`（上游独立记录，非前端加权总分）；
 * - 任职年化 = 天天 ttfund `performance.annualized_return`（百分数）；
 * - 代表作 = `build_manager_representative`（在任满 1 年 + 权益优先 + 任期年化）。
 */
/**
 * 风格标签强度档（与 mgrSection/mgrModel.styleTierClass 同口径）：
 * 由稳定 key 后缀分 is-low / is-mid / is-high，is-high 再加主标签品牌色 is-key。
 */
function styleTierClass(key: string): string {
  const suffix = key.split("_").pop() ?? "";
  if (suffix === "low" || suffix === "small") return "is-low";
  if (suffix === "high" || suffix === "large") return "is-high";
  return "is-mid";
}

/** 近3年风险指标三列（#4024 Phase 2a）：天天 ttfund risk_metrics，回撤为正数幅度 % */
const MANAGER_RISK_3Y_META: Record<
  string,
  { field: string; suffix: string; title: string }
> = {
  manager_max_drawdown_3y: {
    field: "manager_max_drawdown_3y",
    suffix: "%",
    title: "近3年最大回撤幅度（%，天天基金画像）"
  },
  manager_sharpe_3y: {
    field: "manager_sharpe_3y",
    suffix: "",
    title: "近3年夏普比率（天天基金画像）"
  },
  manager_volatility_3y: {
    field: "manager_volatility_3y",
    suffix: "%",
    title: "近3年波动率（%，天天基金画像）"
  }
};

const renderManager: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def } = props;
  const dash = () =>
    h(
      "span",
      { class: "text-sm", style: { color: "var(--text-tertiary)" } },
      "—"
    );

  if (def.key === "manager_score") {
    const v = field(row, "manager_score_percent") as number | null | undefined;
    if (v == null) return dash();
    const rank = field(row, "manager_score_rank") as number | null | undefined;
    const peer = field(row, "manager_score_peer_count") as
      number | null | undefined;
    const asOf = field(row, "manager_score_as_of") as string | null | undefined;
    const parts = ["综合评分百分位（越高越靠前）"];
    if (rank != null && peer != null) parts.push(`同类排名 ${rank}/${peer}`);
    if (asOf) parts.push(`截至 ${asOf}`);
    return h(
      "span",
      { class: "text-sm font-mono", title: parts.join(" · ") },
      v.toFixed(2)
    );
  }

  if (def.key === "manager_tenure") {
    const v = field(row, "manager_tenure_display") as string | null | undefined;
    return v
      ? h("span", { class: "text-sm", title: "从业年限（任职起始日至今）" }, v)
      : dash();
  }

  if (def.key === "manager_annualized") {
    const v = field(row, "manager_annualized_return") as
      number | null | undefined;
    if (v == null) return dash();
    return h("span", { title: "任职年化（天天基金画像）" }, [
      h(RiseFallText, { value: v, size: "sm" })
    ]);
  }

  if (def.key in MANAGER_RISK_3Y_META) {
    const meta = MANAGER_RISK_3Y_META[def.key];
    const v = field(row, meta.field) as number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      { class: "text-sm font-mono", title: meta.title },
      `${v.toFixed(2)}${meta.suffix}`
    );
  }

  if (def.key === "manager_scale") {
    const v = field(row, "manager_scale") as number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      { class: "text-sm font-mono", title: "在管规模（亿元）" },
      `${v.toFixed(2)} 亿`
    );
  }

  if (def.key === "manager_best_return") {
    const raw = field(row, "manager_best_return_display");
    const parsed = parseDisplayPercent(raw);
    if (parsed == null) return dash();
    return h("span", { title: "现任基金最佳回报" }, [
      h(RiseFallText, { value: parsed, size: "sm" })
    ]);
  }

  if (def.key === "manager_representative") {
    const rep = field(row, "manager_representative") as
      | {
          fund_name?: string | null;
          fund_code?: string | null;
          annualized_return?: number | null;
          tenure_days?: number | null;
          basis?: string | null;
        }
      | null
      | undefined;
    if (!rep || !rep.fund_name) return dash();
    const parts = [`代表作：${rep.fund_name}`];
    if (typeof rep.annualized_return === "number") {
      parts.push(`任期年化 ${(rep.annualized_return * 100).toFixed(2)}%`);
    }
    if (typeof rep.tenure_days === "number" && rep.tenure_days > 0) {
      parts.push(`任职 ${rep.tenure_days} 天`);
    }
    if (rep.basis) parts.push(rep.basis);
    return h(
      "span",
      { class: "text-sm ellipsis-cell", title: parts.join(" · ") },
      rep.fund_name
    );
  }

  if (def.key === "manager_fund_count") {
    const v = field(row, "manager_fund_count") as number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      { class: "text-sm", title: "当前在管基金数（天天基金画像）" },
      `${v} 只`
    );
  }

  if (def.key === "manager_style_labels") {
    // 代表作投资风格标签（#2044 纯函数判据，#4024 默认隐藏可选列）：
    // 紧凑展示最多 2 个 Badge（强度高者优先），title 挂全部维度 basis 与依据。
    const labels = (field(row, "manager_style_labels") ?? []) as {
      dim?: string;
      key?: string;
      label?: string;
      basis?: string;
    }[];
    if (!labels.length) return dash();
    const ranked = [...labels].sort((a, b) => {
      const strong = (k?: string) =>
        styleTierClass(k ?? "") === "is-high" ? 0 : 1;
      return strong(a.key) - strong(b.key);
    });
    const shown = ranked.slice(0, 2);
    const title = labels
      .map(
        lb => `${lb.label ?? lb.dim ?? ""}${lb.basis ? `：${lb.basis}` : ""}`
      )
      .join(" · ");
    return h(
      "span",
      { class: "inline-flex items-center gap-1", title },
      shown.map(lb => {
        const tier = styleTierClass(lb.key ?? "");
        const cls = tier === "is-high" ? "is-key" : tier;
        return h(
          "span",
          {
            key: lb.key ?? lb.dim ?? lb.label,
            class: `wl-style-badge ${cls}`,
            title: lb.basis || lb.label
          },
          lb.label ?? "—"
        );
      })
    );
  }

  return dash();
};

/**
 * 基金品类指标列（#4022）：基金经理关联 / 区间与年化收益 / 规模 / 股票仓位 / 晨星评级。
 * 区间收益均为百分数（累计净值口径），缺失统一 `—`。
 */
const FUND_RETURN_TITLES: Record<string, string> = {
  fund_return_1m: "近1月收益（累计净值口径）",
  fund_return_1y: "近1年收益（累计净值口径）",
  fund_return_3y: "近3年收益（累计净值口径）",
  fund_return_ytd: "今年以来收益（累计净值口径）",
  fund_annualized_3y: "近3年年化（最长近3年窗口；覆盖不足365天不出值）"
};

const renderFund: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def } = props;
  const dash = () =>
    h(
      "span",
      { class: "text-sm", style: { color: "var(--text-tertiary)" } },
      "—"
    );

  if (def.key === "fund_manager") {
    const list = field(row, "fund_managers") as
      | { code?: string; name?: string; is_current?: boolean }[]
      | null
      | undefined;
    const managers = (list ?? []).filter(m => m && m.name);
    if (managers.length === 0) return dash();
    const shown = managers
      .slice(0, 2)
      .map(m => m.name)
      .join("、");
    const text =
      managers.length > 2 ? `${shown} 等 ${managers.length} 人` : shown;
    const title = managers
      .map(m => `${m.name}${m.is_current ? "（在任）" : ""}`)
      .join("、");
    return h("span", { class: "text-sm ellipsis-cell", title }, text);
  }

  if (def.key in FUND_RETURN_TITLES) {
    const v = field(row, def.key) as number | null | undefined;
    if (v == null) return dash();
    return h("span", { title: FUND_RETURN_TITLES[def.key] }, [
      h(RiseFallText, { value: v, size: "sm" })
    ]);
  }

  if (def.key === "fund_scale") {
    const v = field(row, "fund_scale") as number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      { class: "text-sm font-mono", title: "基金规模（亿元）" },
      `${v.toFixed(2)} 亿`
    );
  }

  if (def.key === "fund_equity_position") {
    const v = field(row, "fund_equity_position") as number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      {
        class: "text-sm font-mono",
        title: "近似股票仓位（行业配置合计，%）"
      },
      `${v.toFixed(2)}%`
    );
  }

  if (def.key === "fund_sharpe_peer_percentile") {
    const v = field(row, "fund_sharpe_peer_percentile") as
      number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      {
        class: "text-sm font-mono",
        title: `同类夏普分位（0–100，越高越好，约优于 ${Math.round(v)}% 同类；同类样本不足 5 只时不出值）`
      },
      v.toFixed(1)
    );
  }

  if (def.key === "fund_morningstar_rating") {
    const v = field(row, "fund_morningstar_rating") as
      number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      { class: "text-sm", title: "晨星星级评级（3年期口径）" },
      `${v} 星`
    );
  }

  if (def.key === "fund_manager_tenure_return") {
    const v = field(row, "fund_manager_tenure_return") as
      number | null | undefined;
    if (v == null) return dash();
    return h(
      "span",
      {
        title:
          "现任经理任期年化（%，起点后首末两点净值口径；共管取最早任期起点，覆盖不足365天不出值）"
      },
      [h(RiseFallText, { value: v, size: "sm" })]
    );
  }

  // P6-3 #4196：深度证据三列（列设置可选，默认隐藏；与基金详情页同源）
  if (
    def.key === "fund_institution_ratio" ||
    def.key === "fund_manager_holding" ||
    def.key === "fund_weighted_gap"
  ) {
    const ev = evidenceOf(row);
    if (!ev) return dash();
    if (def.key === "fund_institution_ratio") {
      return ev.institution_ratio == null
        ? dash()
        : h(
            "span",
            {
              class: "text-sm font-mono",
              title: `机构占总份额比例（${ev.period || "—"}）`
            },
            `${ev.institution_ratio.toFixed(2)}%`
          );
    }
    if (def.key === "fund_manager_holding") {
      return ev.manager_holding_range
        ? h(
            "span",
            { class: "text-sm ellipsis-cell", title: ev.alignment_basis },
            ev.manager_holding_range
          )
        : h(
            "span",
            {
              class: "text-sm",
              style: { color: "var(--text-tertiary)" },
              title: ev.alignment_basis
            },
            "未披露"
          );
    }
    return ev.weighted_minus_time_pp == null
      ? h(
          "span",
          {
            class: "text-sm",
            style: { color: "var(--text-tertiary)" },
            title: ev.weighted_gap_reason || ev.basis
          },
          "—"
        )
      : h(
          "span",
          {
            title:
              "资金加权差 = 本期加权平均净值利润率 − 份额净值增长率（百分点），非账户 XIRR"
          },
          [h(RiseFallText, { value: ev.weighted_minus_time_pp, size: "sm" })]
        );
  }

  return dash();
};

/**
 * 个股估值列（#4035）：PE(TTM) / PB(LF) 当前值 + 近 5 年历史分位。
 * 主显当前值（如 23.26），副显分位（如 43.5%），title 挂完整口径 / 交易日 / 窗口；
 * 亏损股负 PE 由适配器丢弃为 null（前端显 `—`，不写 0）。
 */
const renderStock: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
  ctx: RenderCtx;
}> = props => {
  const { row, def } = props;
  const dash = () =>
    h(
      "span",
      { class: "text-sm", style: { color: "var(--text-tertiary)" } },
      "—"
    );
  const isPe = def.key === "stock_pe";
  const v = field(row, def.key) as number | null | undefined;
  if (v == null) return dash();
  const pct = field(
    row,
    isPe ? "stock_pe_percentile" : "stock_pb_percentile"
  ) as number | null | undefined;
  const date = field(row, "stock_valuation_date") as string | null | undefined;
  const metric = isPe ? "PE(TTM)" : "PB(LF)";
  const pctText = pct == null ? "—" : `${pct.toFixed(1)}%`;
  const title = [
    `${metric} 当前值 ${v.toFixed(2)}`,
    `近 5 年分位 ${pctText}（0–100，越大越贵）`,
    date ? `交易日 ${date}` : null,
    "来源 Wind 股票域（每日落库）"
  ]
    .filter(Boolean)
    .join(" · ");
  return h("span", { class: "text-sm font-mono", title }, [
    h("span", {}, v.toFixed(2)),
    h(
      "span",
      {
        class: "text-xs",
        style: { color: "var(--text-tertiary)", "margin-left": "4px" }
      },
      pctText
    )
  ]);
};

/**
 * 资金流列（#watchlist 资金面）：个股主力净流入（元）。
 * 符号着色遵循 A 股习惯——净流入（买入主导）着涨色、净流出着跌色；
 * 单位为「亿 / 万」自适应（亿元口径更贴合主力资金量级）。无数据降级 `--`。
 */
const renderFundFlow: FunctionalComponent<{
  row: WatchlistRow;
  def: ColumnDef;
}> = props => {
  const raw = field(props.row, props.def.key);
  const v = typeof raw === "number" ? raw : null;
  if (v == null) {
    return h(
      "span",
      { class: "text-sm", style: { color: "var(--text-tertiary)" } },
      "--"
    );
  }
  // 亿元 / 万元自适应抽到纯函数，抽屉的品类分区与表格列共用同一口径
  return h(
    "span",
    {
      class: "font-mono text-sm",
      style: { color: v > 0 ? "var(--color-rise)" : "var(--color-fall-ink)" },
      title: `主力净流入 ${v.toLocaleString("zh-CN")} 元`
    },
    formatFundFlowAmount(v)
  );
};

/** renderer 类型 -> 函数式组件 的注册表 */
const REGISTRY: Record<
  ColumnRenderer,
  FunctionalComponent<{
    row: WatchlistRow;
    def: ColumnDef;
    ctx: RenderCtx;
  }>
> = {
  product: renderProduct as never,
  date: renderDate as never,
  money: renderMoney as never,
  qty: renderQty as never,
  moneyRatio: renderMoneyRatio as never,
  text: renderText as never,
  notes: renderNotes as never,
  bond: renderBond as never,
  indexVal: renderIndexVal as never,
  drawdown: renderDrawdown as never,
  links: renderLinks as never,
  advisor: renderAdvisor as never,
  manager: renderManager as never,
  fund: renderFund as never,
  stock: renderStock as never,
  sparkline: renderSparkline as never,
  actions: renderActions as never,
  fundFlow: renderFundFlow as never
};

/** 按 renderer 类型取对应函数式组件（模板 <component :is> 用） */
export function resolveRenderer(type: ColumnRenderer) {
  return REGISTRY[type];
}

/** 渲染单个单元格（供测试或命令式调用） */
export function renderCell(
  def: ColumnDef,
  row: WatchlistRow,
  ctx: RenderCtx
): VNode {
  const Comp = resolveRenderer(def.renderer);
  return h(Comp, { row, def, ctx });
}
