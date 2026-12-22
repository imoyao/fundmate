import type { ManagerProfileResult } from "@/api/products";

/**
 * 「基金经理」区块的展示判定（#980 拆分，纯函数）。
 *
 * 原先这些判断写在 computed 里：改一个字段名、或把「≥ 0 算涨」写成「> 0」，
 * 都不会有任何测试报警。抽出来才能钉住。
 */

/**
 * 最佳回报的涨跌色 class。
 *
 * **必须由前端按符号决定**：转换层刻意不返回颜色（服务层给颜色会导致色板分裂成
 * 两套），涨跌语义属于 design.md 的视觉层。涨红跌绿用 --color-rise / --color-fall。
 *
 * `0` 归为涨（不涨不跌在视觉上不涂绿）——与全站 RiseFallText 的 0 处理一致。
 */
export function bestReturnClass(v: number | null | undefined): string {
  if (v == null) return "";
  return v >= 0 ? "is-rise" : "is-fall";
}

/**
 * 最佳回报喂给 MetricCard.valueColor 的 CSS 变量（2026-12-17 重设计）。
 *
 * MetricCard 是 scoped 组件，父级传 class 穿不到内部数值元素；它有专门的
 * `valueColor` prop。这里把同一套涨跌判定映射成令牌字符串，判据与 bestReturnClass
 * 共用（0 归涨、缺失中性），不产生第二套口径。
 * - 涨 → `--color-rise-ink`（白底 5.60:1 / 暗底 7.7:1，design.md 文字级）
 * - 跌 → `--color-fall-ink`
 * - 缺失 → undefined（MetricCard 回退默认 --text-primary，不误涂绿）
 */
export function bestReturnValueColor(
  v: number | null | undefined
): string | undefined {
  const cls = bestReturnClass(v);
  if (cls === "is-rise") return "var(--color-rise-ink)";
  if (cls === "is-fall") return "var(--color-fall-ink)";
  return undefined;
}

/** 从业年限副文案：点明口径，避免把「日历跨度」误读成「累计在任年数」 */
export function tenureCaption(
  tenure: { basis?: string } | null | undefined
): string | undefined {
  if (!tenure) return undefined;
  return tenure.basis === "em_days_derived"
    ? "自首次任职起算"
    : "按任职起始日推算";
}

/**
 * 风格标签 key 后缀 → 三档视觉档位（#2044）。
 *
 * 档位是**强度阶梯不是评价**（集中度高≠坏、中性≠好），故只用墨色/填充权重递进，
 * 不用红绿——那是涨跌语义专用（见 design.md「Badge / Tag」）。size 维度的
 * small/balanced/large 映射到同一阶梯；未知后缀落 mid（中性默认，前向兼容）。
 */
export function styleTierClass(key: string): string {
  const suffix = key.split("_").pop() ?? "";
  if (suffix === "low" || suffix === "small") return "is-low";
  if (suffix === "high" || suffix === "large") return "is-high";
  return "is-mid";
}

/**
 * 风格标签是否为主标签（对应 HTML 原型 `.tag.key` 品牌色强调档）。
 *
 * 主次判据用**信号强度**（high/large = 高集中/大规模 = 该经理最鲜明特征），
 * 不用好坏评价——集中度高≠好，只是更值得先看。三档归一成两档：
 * high/large→主（品牌色），low/small/mid→次（柔和灰底）。
 *
 * 与 `styleTierClass` 共用同一个 key 后缀解析，不产生第二套口径；二者只差
 * 「三档强度」与「两档视觉权重」的表达粒度。
 */
export function styleIsKey(key: string): boolean {
  return styleTierClass(key) === "is-high";
}

/**
 * 档案是否有可展示的任期类数据（决定是否还要给「尚未同步」说明）。
 *
 * 全空时不解释一句，用户会把「整块空白」读成加载失败。
 */
export function hasTenureData(
  p: ManagerProfileResult | null | undefined
): boolean {
  if (!p) return false;
  return (
    p.appointment_date != null ||
    p.tenure_display != null ||
    p.sum_scale != null ||
    (p.funds ?? []).some(f => f.start_date != null)
  );
}

/**
 * 小数收益率 → 带符号百分比文本（红涨绿跌由调用方按符号选令牌）。
 * 后端给小数（0.09 = 9%），前端只做 ×100 + 定精度，不做二次口径换算。
 */
export function ratePercentText(
  v: number | null | undefined,
  digits = 2
): string | undefined {
  if (v == null || !Number.isFinite(v)) return undefined;
  const pct = v * 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}

/**
 * 分年度柱图的几何参数：以 0 为中线，正值向上、负值向下。
 *
 * 柱长与该年收益的**绝对值**成正比（从 0 起，见 design.md「柱状图可读性」）；
 * `maxAbs` 是全体年份绝对值的最大值，由调用方算好后传入（纯函数无状态）。
 * 返回百分比高度（0~50，因为 0 中线占 50%，正负各最多占半区）。
 */
export function annualBarHeight(
  yieldValue: number | null | undefined,
  maxAbs: number
): number {
  if (yieldValue == null || !Number.isFinite(yieldValue) || maxAbs <= 0)
    return 0;
  return (Math.abs(yieldValue) / maxAbs) * 50;
}

/** 年化收益的涨跌色令牌（与 bestReturnValueColor 同源判定，0 归涨） */
export function rateValueColor(
  v: number | null | undefined
): string | undefined {
  return bestReturnValueColor(v);
}

/** 任职基金是否被 fund_limit 截断（后端上限 20，实测最多 42 只） */
export function fundsTruncated(
  p: ManagerProfileResult | null | undefined
): boolean {
  return !!p && p.fund_count > (p.funds ?? []).length;
}

/**
 * 任期跨度文案：`2020-03-01` → `2020-03 ~ 至今`。
 *
 * 空起始日不渲染（调用方按 `undefined` 跳过），不显示「— ~ —」。
 * 精度到月：经理任期以月为粒度阅读，带上日反而是噪声。
 */
export function tenureSpan(
  startDate: string | null | undefined,
  endDate: string | null | undefined
): string | undefined {
  if (!startDate) return undefined;
  const start = startDate.slice(0, 7);
  const end = endDate ? endDate.slice(0, 7) : "至今";
  return `${start} ~ ${end}`;
}

/**
 * 「代表作」口径一句话（#1864）。
 *
 * 后端口径原文走 `representative.basis`（单点实现）；这条只是它缺失时的兜底，
 * 以及基金详情页那枚小标的悬停文案——**不进页面正文**（owner 2026-12-21：
 * 不要解释性文字，用问号悬停给一句简单解释就好）。
 */
export const REPRESENTATIVE_TIP =
  "在任满 1 年 · 权益类优先 · 按任期年化挑选；年化差 ≤3 个百分点时独立管理优先";

/** 悬停提示：「代表作」这个说法本身也只在悬停里出现，页面正文不写标题 */
export function representativeTip(basis?: string | null): string {
  return `代表作：${basis || REPRESENTATIVE_TIP}`;
}

/** 代表作任期年化 → 带符号百分比文本；缺失给 undefined（不写 0%） */
export function representativeAnnualizedText(
  v: number | null | undefined,
  digits = 2
): string | undefined {
  if (v == null || !Number.isFinite(v)) return undefined;
  const pct = v * 100;
  return `${pct > 0 ? "+" : ""}${pct.toFixed(digits)}%`;
}

// ── 经理评分 / 画像（2026-12-22）──
// 后端已把单位统一成「百分数」（43.72 = 43.72%，-27.1 = -27.10%），前端只做文本化，
// 不再 ×100（`ratePercentText` 是给小数口径用的，两者不要混用）。

/** 经理评分口径：只进标题旁问号的悬停，不进页面正文 */
export const MANAGER_SCORE_TIP =
  "各维度为同类基金池中的百分位（越高越靠前）；不同维度的同类池大小不同，不可直接比较绝对差距。";

/** 百分数 → 「43.72%」；缺失给「—」（百分位、胜率等无符号场景） */
export function percentText(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v.toFixed(digits)}%`;
}

/** 带符号百分数 → 「+6.01%」/「-27.10%」；缺失给「—」（收益率场景） */
export function signedPercentText(
  v: number | null | undefined,
  digits = 2
): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

/** 同类排名文案「1081 / 1884」；缺任一给 undefined（不渲染占位） */
export function rankText(
  rank: number | null | undefined,
  total: number | null | undefined
): string | undefined {
  if (
    rank == null ||
    total == null ||
    !Number.isFinite(rank) ||
    !Number.isFinite(total)
  )
    return undefined;
  return `${rank} / ${total}`;
}

/**
 * 同类排名文案「第 35 名 · 共 3513 人」——右侧名次条用。
 * 与 rankText 的区别：rankText 是紧凑的「35 / 3513」（表格），这条是带单位的完整句，
 * 明确告诉用户分子分母口径，避免「148/1654 比 35/3513 差」的误读。
 * 缺任一给 undefined（不渲染占位）。
 */
export function rankCellText(
  rank: number | null | undefined,
  total: number | null | undefined
): string | undefined {
  if (
    rank == null ||
    total == null ||
    !Number.isFinite(rank) ||
    !Number.isFinite(total)
  )
    return undefined;
  return `第 ${rank} 名 · 共 ${total} 人`;
}

/**
 * 名次条宽度百分比：直接用上游百分位（越高越靠前），并夹到 [2, 100] 保证可见。
 * 各维度池大小不同、名次不可比，故条的语义是「击败同类比例」而非名次绝对值。
 * 无百分位返回 0（条不填充，配合文案仍可读）。
 */
export function rankBarPercent(v: number | null | undefined): number {
  if (v == null || !Number.isFinite(v)) return 0;
  return Math.max(2, Math.min(100, v));
}

// ── 子弹图（2026-12-22 可视化改造）──
// 综合评分是上游「综合评价」独立记录（结论层），不是 6 能力之一：抽成顶部 KPI，
// 不进六边形雷达。雷达只画 6 能力，右侧子弹图用背景三档带 + 中心条 + 50% 中位线
// 表达每项在同类中的位置。

/** 子弹图中心条宽度：百分位直接作宽度并夹到 [0,100]（0 就是 0，不像名次条保底 2%） */
export function bulletBarPercent(v: number | null | undefined): number {
  if (v == null || !Number.isFinite(v)) return 0;
  return Math.max(0, Math.min(100, v));
}

/** 子弹图定性分档：弱(<50) / 中(50~80) / 优(≥80)；缺值归「弱」但不渲染条 */
export type BulletBand = "weak" | "mid" | "strong";
export function bulletBand(v: number | null | undefined): BulletBand {
  if (v == null || !Number.isFinite(v) || v < 50) return "weak";
  if (v < 80) return "mid";
  return "strong";
}

/** 数据连接页深链（`?provider=` 直达那张卡），与 Agent 能力卡的 connectPath 同口径 */
export function connectPath(card: string): string {
  return `/settings/mcp-connections?provider=${encodeURIComponent(card)}`;
}
