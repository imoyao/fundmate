/**
 * PnlCalendar 的共享小工具（#1925 拆 `PnlCalendarGrid` 时抽出；#1942 扩为三个格子视图共用）。
 *
 * 日 / 月 / 年三粒度都要构造请求区间、格子日期、四态文案与色深档位。这些规则
 * **必须只有一份实现**：两处各写一份 `padStart` 迟早漏掉补零（后端只认 `YYYY-MM-DD`），
 * 两处各写一份状态文案则会出现「同一个状态在日历图叫未同步、在方格图叫没数据」。
 */

import type { PnlCalendarGranularity, PnlCalendarState } from "@/api/summary";

/**
 * 数字口径（#1942 ②）：看金额还是看收益率。
 *
 * 三视图（日历图 / 方格图 / 柱状图）共用同一个开关，切换时**不重新请求**——
 * `days[].rate` / `periods[].rate` 与 `range_rate` 后端早就一并下发了，
 * 前端只换显示口径，不做任何二次计算（这是本组件一贯的硬约束）。
 */
export type PnlCalendarValueMode = "amount" | "rate";

/** 口径选项（SegmentedControl 的入参；两个口径都要有中文名，别只放「元 / %」） */
export const VALUE_MODE_OPTIONS = [
  { label: "金额", value: "amount" },
  { label: "收益率", value: "rate" }
] as const;

/* ── 粒度可选项（#2033：宿主可约束本组件能用哪几档）────────────────────────
 *
 * 三粒度是**组件的完整能力**，但**不是每个宿主都需要全三档**：资产总览右卡是
 * 与左卡并排的等高兄弟容器（卡片体锁死 280px），日粒度的「一屏一个月」在那个
 * 高度里既排不下也读不清，且下钻链（年→月→日）会把用户带进一个本卡装不下的形态。
 * 故把「能用哪几档」做成宿主可控的 prop，而不是在某一处硬写死日粒度。
 *
 * **日粒度的家在投资概览页**（welcome 满宽日历），那里有整屏宽度与高度。
 * 不传 `granularities` 的宿主（welcome / 账户详情）仍是三档，行为逐像素不变。 */

/** 全站默认的三档粒度，顺序即控件排里的展示顺序（改这里等于改全站默认） */
export const ALL_GRANULARITIES: readonly PnlCalendarGranularity[] = [
  "day",
  "month",
  "year"
];

/** 粒度的中文标签（SegmentedControl 的入参；与控件排的历史文案一致，勿改字） */
const GRANULARITY_LABELS: Record<PnlCalendarGranularity, string> = {
  day: "日收益",
  month: "月收益",
  year: "年收益"
};

/** 下钻的下一档（`null` = 叶子，日粒度不可再下钻） */
const NEXT_GRANULARITY: Record<
  PnlCalendarGranularity,
  PnlCalendarGranularity | null
> = {
  day: null,
  month: "day",
  year: "month"
};

/**
 * 控件排的粒度选项：按 `ALL_GRANULARITIES` 的固定顺序过滤出宿主允许的那几档。
 *
 * 顺序不跟传入数组走（那会让同一组控件在不同宿主里顺序不同），只取并集。
 */
export function granularityOptions(
  allowed: readonly PnlCalendarGranularity[]
): { label: string; value: PnlCalendarGranularity }[] {
  return ALL_GRANULARITIES.filter(g => allowed.includes(g)).map(g => ({
    label: GRANULARITY_LABELS[g],
    value: g
  }));
}

/** 默认粒度 = 允许集合里最靠前的一档（宿主排掉日粒度后自然落到月粒度） */
export function defaultGranularity(
  allowed: readonly PnlCalendarGranularity[]
): PnlCalendarGranularity {
  return ALL_GRANULARITIES.find(g => allowed.includes(g)) ?? "day";
}

/**
 * 当前粒度可否继续下钻，以及下钻到哪一档。
 *
 * 目标档不在宿主允许的集合里就返回 `null`——**必须在动手下钻之前问**
 * （年 → 月 → 日是逐级收窄的链，只挡住控件挡不住点击：格子与柱体同样可点）。
 * 少问一次的后果就是「控件里没有日粒度，点年格却掉进了日日历」这种来路不明的形态。
 */
export function nextGranularity(
  granularity: PnlCalendarGranularity,
  allowed: readonly PnlCalendarGranularity[]
): PnlCalendarGranularity | null {
  const next = NEXT_GRANULARITY[granularity];
  return next !== null && allowed.includes(next) ? next : null;
}

/**
 * 取该单元在当前口径下的数值。
 *
 * 缺数据（`pnl == null`）时两个口径都回 `null`——**不许回 0**：
 * 「休市 / 未同步 / 无持仓」在收益率口径下同样不是 0.00%。
 * 收益率另有自己的 `null`（无前一日基准），故要按口径分别取。
 */
export function valueIn(
  mode: PnlCalendarValueMode,
  pnl: number | null,
  rate: number | null
): number | null {
  if (pnl == null) return null;
  return mode === "rate" ? rate : pnl;
}

/** 取该月首日（存 1 号，避免时区漂移） */
export function firstOfMonth(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), 1);
}

/** `YYYY-MM-DD`（本地时区，月 / 日补零） */
export function ymd(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

/**
 * ISO 日期的星期（`Date.getDay()` 值：0=周日，1=周一 … 6=周六）。
 *
 * **必须按本地时区构造**：`new Date("2026-09-05")` 会被解析成 UTC 午夜，
 * 在东八区之外的时区取 `getDay()` 会错位一天（西半球直接退到前一天）。
 * 日历图的列归属全靠它，错一天就是整月错位。
 */
export function weekdayOf(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).getDay();
}

/** `Date.getDay()` 值 → 中文单字列头 */
const WEEKDAY_LABELS = ["日", "一", "二", "三", "四", "五", "六"] as const;

export function weekdayLabel(weekday: number): string {
  return WEEKDAY_LABELS[weekday] ?? "";
}

/**
 * 六态的**格内小标签**（#1942 从四态扩为六态）。
 *
 * 格子空间只放得下 3–4 个字，完整解释在 tooltip / aria（见 `stateDescription`）。
 * 关键是「休市」与「未同步」不能混用：#1942 之前两者共用一个状态码，
 * 于是一个月里凡净值没同步到的交易日全显示「休市」，用户看到的就是
 * 「9 月一半都是休市，和实际不符」——市场没关门，是数据没同步。
 */
const STATE_TAG: Record<PnlCalendarState, string> = {
  updown: "",
  zero: "0.00",
  // #1917：部分断档。数值照常显示，只是可信度低——用「※」标记，
  // 用户扫一眼就知道「这天有东西没更新到」，aria/tooltip 有完整说明。
  partial: "※",
  // 用户明确要求：不要说「无历史价格序列」——那是实现语言，用户看不懂，
  // 且会被误解成「我的理财出问题了」。产品语言是「暂无每日估值」。
  no_price: "暂无估值",
  // 开盘日却一个可用价都没有：净值还没发布，或每日同步任务没跑。用户能处置。
  no_data: "未同步",
  // 当天没有仓位（建仓前 / 清仓后）：与休市、缺数据都无关
  no_position: "无持仓",
  // 非 A 股开盘日：周末 / 法定节假日 / 调休补班的周末（真·休市）
  closed: "休市"
};

export function stateTag(state: PnlCalendarState): string {
  return STATE_TAG[state];
}

/**
 * 该态是否**携带真实数值**（可显示金额 / 收益率）。
 *
 * `partial` 算有值：数字可信，只是不全（#1917 的 C 方案）。其余五态只出态标签，
 * **绝不补 0**。格子（`PnlCalendarTile`）与悬浮卡片（`PnlCalendarUnitTip`）共用这一份判据，
 * 否则会出现「格子里是 ※、卡片里是 0.00 元」这种自相矛盾。
 */
export function hasValueState(state: PnlCalendarState): boolean {
  return state === "updown" || state === "zero" || state === "partial";
}

/**
 * 是否「月键」（`YYYY-MM`）。
 *
 * **不能靠 `length === 7` 判**（#875 扩粒度后）：季键 `YYYY-Qn` 也是 7 字符，
 * 靠长度会把季键误读成月键。正确判据是「精确匹配 `YYYY-MM` 形状」——
 * 四位数年份 + 连字符 + 两位数字月份。
 */
export function isMonthKey(name: string): boolean {
  return /^\d{4}-\d{2}$/.test(name);
}

/**
 * 单元的可读名：日粒度传 `2026-01-05`，月粒度传 `2026-01`，年粒度传 `2026`。
 *
 * 月键的判定用 `isMonthKey`（精确匹配 `YYYY-MM`），**不是**「键长即粒度」——
 * #875 加了季键 `YYYY-Qn`（同为 7 字符）后，「长度 == 7」不再唯一对应月键。
 */
export function readableName(name: string): string {
  if (isMonthKey(name))
    return `${name.slice(0, 4)} 年 ${Number(name.slice(5))} 月`;
  if (name.length === 4) return `${name} 年`;
  return name;
}

/**
 * 态本身的解释（**不含**日期与数值），悬浮卡片的注释行与 `aria-label` 共用同一句。
 *
 * #1917 起「数值可信但不全」与「没有数据」必须说清区别：`partial` 是前者
 * （金额照给，只是可能漏了几只未更新的标的），`no_data` 是后者（开盘日却一个价都没有）。
 *
 * 文案纪律（2026-10-17 用户反馈：「数据可信，但不完整」AI 感太重，人类读不懂）：
 * 说**事实**不说评价——partial 就讲清「金额怎么来的、缺了谁」，不写
 * 「可信 / 完整」这类抽象判断。真实库最常见的 partial 成因是持仓停牌
 * （如 SH601198 09-15 起停牌，上游无行情）：那是标的不开盘，不是系统漏同步，
 * 文案要让人能自己得出这个判断，而不是暗示「数据坏了」。
 */
export function stateNote(state: PnlCalendarState): string {
  if (state === "partial") {
    return "部分标的没更新估值：金额只算了已更新的部分（也可能是持仓停牌）";
  }
  if (state === "no_price") {
    return "该产品按日没有估值序列（银行理财、投顾组合、实物资产等），不参与收益计算";
  }
  if (state === "no_data") {
    return "开盘日，但一个当天估值都没取到（净值未发布，或每日同步任务没跑）";
  }
  if (state === "no_position") {
    return "当天没有持仓（建仓前 / 清仓后）";
  }
  if (state === "closed") {
    return "非 A 股开盘日（周末 / 法定节假日 / 调休补班的周末）";
  }
  if (state === "zero") {
    return "当天收益为 0（真零，不是缺数据）";
  }
  return "";
}

/**
 * 单元的完整描述（`aria-label` 用，一行读完）。
 *
 * 与悬浮卡片共用 `stateNote` / `readableName`，避免「悬停说是未同步、读屏说是休市」
 * 这类分叉；卡片另有排版层级，但文字同源。
 */
export function stateDescription(
  name: string,
  state: PnlCalendarState,
  pnl: number | null,
  estimatedPnl: number | null = null
): string {
  const label = readableName(name);
  const note = stateNote(state);
  const value = pnl == null ? "" : `盈亏 ${pnl} 元；`;
  // #1752：估值 vs 实际对照（有估值行才读得到）——与悬浮卡片同一措辞
  const est =
    estimatedPnl == null
      ? ""
      : pnl == null
        ? `估值 ${estimatedPnl} 元；`
        : `估值 ${estimatedPnl} 元；实际 ${pnl} 元；`;
  const base = note
    ? `${label}：${value}${note}`
    : `${label}：${value}盈亏 ${pnl ?? 0} 元`;
  return est ? `${base} ${est}` : base;
}

/** 星期几（`周三`）——日粒度的悬浮卡片用；非日期键回空串 */
export function weekdayName(name: string): string {
  if (name.length !== 10) return "";
  return `周${WEEKDAY_LABELS[weekdayOf(name)] ?? ""}`;
}

/** 区间内最大绝对盈亏（色深与柱高共用的分母；0 表示全是零收益 / 无数据） */
export function maxAbsPnl(values: (number | null)[]): number {
  let max = 0;
  for (const v of values) {
    if (v != null) max = Math.max(max, Math.abs(v));
  }
  return max;
}

/**
 * 色深档位：0（浅）/ 1（中）/ 2（深），由 |收益| / 区间内最大值决定。
 *
 * **绝不为了视觉冲击加深底色**：上限对应的填充比例是算出来的（见 `PnlCalendarTile`
 * 的配色注释，涨色 12% 是 WCAG AA 的硬顶）。
 */
export function intensity(pnl: number | null, maxAbs: number): 0 | 1 | 2 {
  if (pnl == null || maxAbs === 0) return 0;
  const ratio = Math.abs(pnl) / maxAbs;
  if (ratio >= 0.6) return 2;
  if (ratio >= 0.25) return 1;
  return 0;
}

// ── 区间计算（#1942 从 index.vue 抽出：纯函数，与「发什么请求 / 显示什么标签」解耦）──

/** 今年（年视图区间的右端） */
export function currentYear(): number {
  return new Date().getFullYear();
}

/**
 * 年视图的起始年份：`first_txn_date`（最早一笔改变份额的流水）所在年。
 *
 * 起点未知时**回落到今年**——那只会让年视图短暂只显示一年，而 `index.vue` 的
 * `load()` 拿到第一次响应后会用真实起点重取一次。
 * **不要**改成写死的年数窗口（#1925 的 `YEAR_WINDOW = 3` 就是这么做的）：
 * 窗口边界与真实建仓年份无关，用户会看到「投资以来」缺了最早的几年。
 *
 * ⚠️ 代价要知情（真实库只读探针，2026-10-07，家庭 154 笔持仓 / 151 笔在用）：
 * 起点从此固定为**最早一笔流水**（实测 2023-03-13）⇒ 区间 1391 天，
 * `granularity=year` 单次 **6.08s**（同年 366 天的 month 视图 1.66s、整月 0.75s）。
 * 区间长度与耗时近似线性，故年份逐年增加会继续变慢。这是「投资以来每一年一格」
 * 的直接代价，不是回归；根治要给日序列做物化快照（#1926，读时计算 → 写时计算）。
 * 在那之前**不要再往后拉区间**（例如把起点再提前），否则会变成明显的卡顿。
 */
export function firstInvestmentYear(firstTxnDate: string | null): number {
  return firstTxnDate ? Number(firstTxnDate.slice(0, 4)) : currentYear();
}

/** 当前粒度要请求的闭区间（日=当月，月=当年，年=投资以来 → 今年） */
export function rangeFor(
  granularity: PnlCalendarGranularity,
  cursor: Date,
  firstTxnDate: string | null
): { start: string; end: string } {
  const year = cursor.getFullYear();
  const month = cursor.getMonth();
  if (granularity === "month") {
    return { start: `${year}-01-01`, end: `${year}-12-31` };
  }
  if (granularity === "year") {
    // 投资以来：起点取最早流水那一年，终点取今年。**不跟随游标**——
    // 往前翻只会有建仓前的空年份，往后翻本来就是空的，故年视图没有区间导航。
    const from = firstInvestmentYear(firstTxnDate);
    return { start: `${from}-01-01`, end: `${currentYear()}-12-31` };
  }
  const last = new Date(year, month + 1, 0).getDate();
  return {
    start: `${year}-${String(month + 1).padStart(2, "0")}-01`,
    end: ymd(new Date(year, month, last))
  };
}

/** 当前浏览区间的标签（导航中键 / 区间标签、合计行、柱状图 aria 共用同一份） */
export function rangeLabelFor(
  granularity: PnlCalendarGranularity,
  cursor: Date,
  firstTxnDate: string | null
): string {
  if (granularity === "year") {
    const from = firstInvestmentYear(firstTxnDate);
    const to = currentYear();
    return from < to ? `${from}–${to} 年` : `${to} 年`;
  }
  const year = cursor.getFullYear();
  if (granularity === "month") return `${year} 年`;
  return `${year} 年 ${cursor.getMonth() + 1} 月`;
}
