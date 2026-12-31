/**
 * 职业生涯时间线的行模型（纯函数，不依赖 Vue）。
 *
 * 为什么要有这一层：经理详情页（ManagerEvidenceMatrix）与深度报告
 * （ReportCareerTimeline）画的是同一份 `/api/products/manager-career/` 事实，
 * 此前两处各写一份「段 + 下方断点灰字」，同一个事实两个出口。现在两页共用
 * CareerTimeline 组件，而「哪些行、什么顺序、空档说多长」这些判断集中在这里，
 * 组件只负责把行画出来（design.md「职业生涯时间线」）。
 *
 * 三类行，全部落在同一根轴上、按时间排序：
 * - segment：一个任职段（有无净值都画，无净值段空心节点）；
 * - ghost：接口 gaps 里 `kind='unavailable'`、却对不上任何可见段的条目——它其实
 *   是一段没有净值的任职（典型：窗口之外那段），所以带起止日期画成段，而不是一行「断点」；
 * - gap：两段之间的日期空档，只写时长，不重复两侧日期（日期就是上下两段的边界）。
 */
import type {
  CareerGap,
  CareerSegment,
  CareerStability
} from "@/api/products/managerCareer";

export interface CareerTimelineSegmentRow {
  type: "segment";
  key: string;
  start: string | null;
  end: string | null;
  segment: CareerSegment;
}

export interface CareerTimelineGhostRow {
  type: "ghost";
  key: string;
  start: string | null;
  end: string | null;
  note: string;
}

export interface CareerTimelineGapRow {
  type: "gap";
  key: string;
  start: string;
  end: string;
  /** 「日期空档 · 约 8 个月」；算不出时长时只有「日期空档」 */
  label: string;
}

export type CareerTimelineItem =
  CareerTimelineSegmentRow | CareerTimelineGhostRow | CareerTimelineGapRow;

/** 无净值任职段在时间线上的占位名：接口没给公司名（它只出现在 gaps 里） */
export const GHOST_COMPANY_NAME = "任职记录";

const DAY_MS = 24 * 60 * 60 * 1000;
/** 一个月按 30.44 天折算（365.25 / 12）；空档只是量级提示，不追求日历级精确 */
const MONTH_DAYS = 30.4375;
/** 不足这个天数直接说「N 天」，再说「约 1 个月」反而更不准 */
const MIN_DAYS_AS_MONTH = 28;

/** 解析 `YYYY-MM-DD`；按 UTC 取值，避免跨时区把日期挪一天。非法输入返回 null */
export function parseIsoDate(value: string | null | undefined): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((value || "").trim());
  if (!match) return null;
  const time = Date.UTC(
    Number(match[1]),
    Number(match[2]) - 1,
    Number(match[3])
  );
  return Number.isFinite(time) ? time : null;
}

/** 两个 ISO 日期相差的天数（end - start，向下取整）；任一端解析不出返回 null */
export function daysBetween(
  start: string | null | undefined,
  end: string | null | undefined
): number | null {
  const from = parseIsoDate(start);
  const to = parseIsoDate(end);
  if (from === null || to === null) return null;
  return Math.floor((to - from) / DAY_MS);
}

/**
 * 空档时长的人话：不足一个月说「N 天」，之后说「约 N 个月」，满一年说「约 N 年 M 个月」。
 * 起止缺失或倒挂时返回空串——调用方只写「日期空档」，不编一个数字出来。
 */
export function gapDurationLabel(
  start: string | null | undefined,
  end: string | null | undefined
): string {
  const days = daysBetween(start, end);
  if (days === null || days <= 0) return "";
  if (days < MIN_DAYS_AS_MONTH) return `${days} 天`;
  const months = Math.round(days / MONTH_DAYS);
  const years = Math.floor(months / 12);
  const restMonths = months % 12;
  if (years === 0) return `约 ${Math.max(months, 1)} 个月`;
  return restMonths ? `约 ${years} 年 ${restMonths} 个月` : `约 ${years} 年`;
}

/** 空档行的整句备注 */
export function gapRowLabel(
  start: string | null | undefined,
  end: string | null | undefined
): string {
  const duration = gapDurationLabel(start, end);
  return duration ? `日期空档 · ${duration}` : "日期空档";
}

/**
 * 后端 reason 枚举翻成人话。
 *
 * `detailed`（深度报告）多给一句「为什么没有」；两种密度都不写「显式留空不硬连」
 * 这类实现承诺——「—」已经把留空画出来了，机制说明不进页面正文（design.md）。
 */
export function careerReasonText(
  reason: string | null | undefined,
  detailed: boolean
): string {
  if (reason === "no_public_nav") {
    return detailed ? "无公开净值（公转私 / 无净值覆盖）" : "无公开净值";
  }
  if (reason === "no_fund_history") return "无历任基金记录";
  return detailed ? "无公开净值，收益留空" : "无公开净值";
}

/**
 * 一条 `unavailable` 断点是不是在复述某个无净值段。
 *
 * 后端给无净值段同时产出两样：segments 里一条 `available=false` 的段，gaps 里一条
 * `kind='unavailable'` 的断点。断点的起点在段没有 `start_date` 时会取上一段的终点
 * （见 manager_career_chain._link_segments），所以不能要求两头都相等：
 * 段自己缺的那一头不参与比较，只比段**给出了**的那一头。
 */
function restatesSegment(gap: CareerGap, seg: CareerSegment): boolean {
  if (seg.available) return false;
  const startMatches = seg.start_date === null || seg.start_date === gap.start;
  const endMatches = seg.end_date === null || seg.end_date === gap.end;
  return startMatches && endMatches;
}

/** 排序键：起点在前；没有起点的行排到最后（无法定位在时间轴上的不该插队） */
function sortKey(item: CareerTimelineItem): string {
  if (item.type === "gap") return item.start;
  return item.start ?? item.end ?? "\uffff";
}

/**
 * 把 segments 与 gaps 合并成时间线行。
 *
 * - `unavailable` 断点若与某个无净值段同区间：不画（段本身已经写了「无公开净值」）；
 * - `unavailable` 断点对不上任何段：画成 ghost 行（带起止日期）；
 * - 其余 kind（`gap`）：画成轴上的一截空档；两端日期缺一个就无法定位、也算不出时长，
 *   这一条不画——留一行没有位置的「断点」正是旧版看不懂的原因。
 */
export function buildCareerTimelineItems(
  segments: CareerSegment[],
  gaps: CareerGap[],
  detailed = false
): CareerTimelineItem[] {
  const rows: CareerTimelineItem[] = segments.map(seg => ({
    type: "segment" as const,
    key: `segment:${seg.stint_key}`,
    start: seg.start_date,
    end: seg.end_date,
    segment: seg
  }));

  gaps.forEach((gap, index) => {
    if (gap.kind === "unavailable") {
      if (segments.some(seg => restatesSegment(gap, seg))) return;
      rows.push({
        type: "ghost",
        key: `ghost:${gap.start ?? ""}:${gap.end ?? ""}:${index}`,
        start: gap.start,
        end: gap.end,
        note: careerReasonText(gap.reason, detailed)
      });
      return;
    }
    if (!gap.start || !gap.end) return;
    rows.push({
      type: "gap",
      key: `gap:${gap.start}:${gap.end}:${index}`,
      start: gap.start,
      end: gap.end,
      label: gapRowLabel(gap.start, gap.end)
    });
  });

  // Array.prototype.sort 是稳定排序：同起点的行保持「段在前、空档在后」的插入顺序
  return [...rows].sort((a, b) => {
    const byStart = sortKey(a).localeCompare(sortKey(b));
    if (byStart !== 0) return byStart;
    const endA = a.type === "gap" ? a.end : (a.end ?? "");
    const endB = b.type === "gap" ? b.end : (b.end ?? "");
    return endA.localeCompare(endB);
  });
}

/** 无净值段的说明文字；有净值的段没有附注 */
export function segmentNote(seg: CareerSegment, detailed: boolean): string {
  return seg.available ? "" : careerReasonText(seg.reason, detailed);
}

/**
 * 收尾总结：narrative 原样展示（不解析、不截字符串——口径由服务层负责）；
 * 深度报告多给一项「各段年化极差」，它只在后端算出来时才有。
 */
export function stabilitySummary(
  stability: CareerStability | null | undefined,
  detailed: boolean
): string[] {
  if (!stability?.narrative) return [];
  const parts = [stability.narrative];
  if (
    detailed &&
    stability.annualized_dispersion_pp !== null &&
    stability.annualized_dispersion_pp !== undefined
  ) {
    parts.push(`各段年化极差 ${stability.annualized_dispersion_pp} 个百分点`);
  }
  return parts;
}
