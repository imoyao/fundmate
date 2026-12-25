import type {
  ManagerAttributionBlock,
  ManagerCorrelationBlock,
  ManagerCorrelationPair,
  ManagerQuadrantCell
} from "@/api/products";

/**
 * 经理深度分析的展示判定（纯函数，可单测）。
 *
 * ## 为什么不叫「超额分解」
 *
 * 最初想画「超额拆成 市场 / 小盘 / 风格 / 选股 四段」的堆叠条，但后端只给 β 与 α，
 * **没给各腿的均值贡献**。要画那条就得在前端用 β × 因子均值自己算——那是第二份口径，
 * 且与后端的年化 α 必然对不上（一个含漂移修正、一个不含）。
 * 所以这张图如实叫「因子暴露」：画 β，α 单独做徽标。**缺数据时降级成一张可读的图，
 * 好过用推算值把图填满。**
 *
 * ## 颜色两套，别混
 *
 * - 涨跌（α、象限月均超额、回撤）走 `--color-rise/fall`，0 归涨（与全站 RiseFallText 一致）；
 * - 相关性是**强度不是好坏**，用墨色/填充权重递进，不涂红绿——相关 0.95 不等于「好」。
 */

const TIER_LABELS: Record<string, string> = {
  large: "大盘",
  mid: "中盘",
  small: "小盘",
  micro: "微盘"
};

export function tierLabel(tier: string | null | undefined): string {
  if (!tier) return "—";
  return TIER_LABELS[tier] ?? tier;
}

/** 因子腿口径定义（ManagerDeepAnalysis 的因子腿标签 ⓘ，不放页脚常驻文字） */
export const LEG_BASIS =
  "市场腿为偏股混合型基金指数、小盘腿为万得微盘股、成长价值腿为大盘成长减大盘价值（已做股息漂移校正）；α 与象限都按这套口径计算。";

/** 档位来源文案：用户必须一眼看出「这是算的」还是「你指定的」 */
export function tierSourceLabel(source: string | undefined): string {
  if (source === "user") return "你指定";
  if (source === "data") return "数据判定";
  return "未判定";
}

/**
 * 建议档的补充文案。三种情形分开说，因为用户的下一步动作完全不同：
 * - 达门槛：不必补，直接是结论；
 * - 未达门槛但有建议：给置信度，让用户判断要不要确认/改选；
 * - 连建议都没有（A 股仓位不足等）：说明为什么判不了。
 */
export function suggestionText(
  confidence: number | null | undefined,
  thresholdMet: boolean | undefined,
  reason?: string | null
): string {
  if (thresholdMet) return "证据充分";
  if (confidence == null) return reason || "证据不足";
  return `证据偏弱（${confidence.toFixed(2)}%）`;
}

/** α 徽标的三态：显著为正 / 显著为负 / 不显著。**「不显著」本身就是结论**，不能省 */
export type AlphaTone = "positive" | "negative" | "flat";

export function alphaTone(
  attribution: ManagerAttributionBlock | null | undefined
): AlphaTone {
  if (!attribution?.available) return "flat";
  const t = attribution.alpha_t;
  const a = attribution.alpha_annual;
  if (t == null || a == null) return "flat";
  if (t >= 2 && a > 0) return "positive";
  if (t <= -2 && a < 0) return "negative";
  return "flat";
}

export function alphaToneText(
  attribution: ManagerAttributionBlock | null | undefined
): string {
  const tone = alphaTone(attribution);
  if (tone === "positive") return "选股超额显著";
  if (tone === "negative") return "超额显著为负";
  return "超额不显著";
}

/**
 * β 条宽度百分比：以 `maxAbs` 为满格，**从 0 中线向两侧延伸**。
 *
 * 从 0 起而不是从最小值起（design.md「柱状图可读性」）：β 有正负，若按最小值归一，
 * −0.05 会被画成半格，读起来像「有一定暴露」，方向也看不出来。
 */
export function betaBarPercent(
  value: number | null | undefined,
  maxAbs: number
): number {
  if (value == null || !Number.isFinite(value) || maxAbs <= 0) return 0;
  return Math.min(50, (Math.abs(value) / maxAbs) * 50);
}

export function betaMaxAbs(
  betas: Record<string, number> | null | undefined
): number {
  if (!betas) return 0;
  const vals = Object.values(betas).filter(v => Number.isFinite(v));
  return vals.length ? Math.max(...vals.map(v => Math.abs(v))) : 0;
}

/** β 腿的中文名（顺序即展示序：市场 → 小盘 → 成长价值） */
export const FACTOR_LABELS: Array<{ key: string; label: string }> = [
  { key: "market", label: "市场" },
  { key: "size", label: "小盘" },
  { key: "style", label: "成长价值" }
];

/** 象限格的涨跌令牌：0 归涨（不涨不跌不涂绿，与全站一致） */
export function excessColorVar(
  v: number | null | undefined
): string | undefined {
  if (v == null || !Number.isFinite(v)) return undefined;
  return v >= 0 ? "var(--color-rise-ink)" : "var(--color-fall-ink)";
}

/**
 * 象限格的**数据不足**判定：月数太少时均值会被单月极端值主导。
 *
 * 阈值 6 个月 ≈ 半年：少于半年的均值只能当逸事读，界面必须标出来而不是照常涂色。
 */
export const MIN_QUADRANT_MONTHS = 6;

export function quadrantSparse(
  cell: ManagerQuadrantCell | null | undefined
): boolean {
  return !cell || !cell.months || cell.months < MIN_QUADRANT_MONTHS;
}

/**
 * 相关性强度分档（**强度不是好坏**）。
 *
 * 三种解读完全不同，界面必须能区分：
 * - `high`（>0.9）：多只基金其实是同一只 → 「买一只就够」；
 * - `mid`：同框架、不同赛道权重 → 正常；
 * - `low`（<0.6）：挂同一人名、跑不同策略 → 要么真多策略，要么挂名（要结合任职日期看）。
 */
export type CorrTone = "high" | "mid" | "low";

export function corrTone(corr: number | null | undefined): CorrTone | null {
  if (corr == null || !Number.isFinite(corr)) return null;
  if (corr > 0.9) return "high";
  if (corr < 0.6) return "low";
  return "mid";
}

export function corrToneLabel(corr: number | null | undefined): string {
  const tone = corrTone(corr);
  if (tone === "high") return "高度同质";
  if (tone === "low") return "差异明显";
  if (tone === "mid") return "部分重叠";
  return "样本不足";
}

/** 单条相关系数 → 文案；`sample_short` 时必须带标注（数值照给） */
export function corrCellText(
  pair: ManagerCorrelationPair | null | undefined
): string {
  if (!pair || pair.corr == null) return "—";
  const base = pair.corr.toFixed(2);
  return pair.sample_short ? `${base}（样本不足）` : base;
}

/**
 * 矩阵格的紧凑文案：`0.94†` 用上标标「样本不足」，完整解释放 cell `title` 悬停。
 * 矩阵里塞「0.94（样本不足）」会把每格撑变形，与 `HoldingCorrelationMatrix` 同纪律。
 */
export const CORR_SHORT_MARK = "†";

export function corrMatrixText(
  pair: ManagerCorrelationPair | null | undefined
): string {
  if (!pair || pair.corr == null) return "—";
  return `${pair.corr.toFixed(2)}${pair.sample_short ? CORR_SHORT_MARK : ""}`;
}

export function corrMatrixTitle(
  pair: ManagerCorrelationPair | null | undefined,
  nameA: string,
  nameB: string
): string {
  if (!pair) return "共同交易日不足，无法计算";
  if (pair.corr == null) return `${nameA} 与 ${nameB}：样本不足，无法计算`;
  return `${nameA} 与 ${nameB}：${pair.corr.toFixed(2)} · 共同交易日 ${pair.days} 天${
    pair.sample_short ? "（样本不足，仅供参考）" : ""
  }`;
}

/** 强度文字（与 `corrToneLabel` 的旧兼容语义分开：null 是「无数据」不是「样本不足」） */
export function corrStrengthLabel(corr: number | null | undefined): string {
  const tone = corrTone(corr);
  if (tone === "high") return "高度同质";
  if (tone === "mid") return "部分重叠";
  if (tone === "low") return "差异明显";
  return "—";
}

export interface CorrelationMatrixCell {
  code: string;
  name: string;
  corr: number | null;
  days: number | null;
  sampleShort: boolean;
  text: string;
  title: string;
  tone: CorrTone | "self" | "none";
}

export interface CorrelationListPair {
  a: string;
  b: string;
  nameA: string;
  nameB: string;
  corr: number | null;
  days: number;
  sampleShort: boolean;
  text: string;
  title: string;
  tone: CorrTone | "none";
  strength: string;
}

export interface CorrelationMatrixView {
  funds: Array<{ code: string; name: string }>;
  rows: Array<{
    fund: { code: string; name: string };
    cells: CorrelationMatrixCell[];
  }>;
  /** 按相关系数降序，null 末尾；列表视图用 */
  pairs: CorrelationListPair[];
}

/**
 * 从后端 `correlation` 块派生对称矩阵 + 排序列表（纯函数，可单测）。
 * 基金名称优先取 `block.funds`，缺后端名称时降级为代码，绝不显示空白轴。
 */
export function buildCorrelationMatrixView(
  block: ManagerCorrelationBlock | null | undefined
): CorrelationMatrixView {
  const funds = (
    block?.funds?.length
      ? block.funds
      : (block?.codes ?? []).map(code => ({ code, name: code }))
  ).map(f => ({
    code: f.code,
    name: f.name || f.code
  }));
  const nameOf = (code: string): string =>
    funds.find(f => f.code === code)?.name ?? code;
  const pairMap = new Map<string, ManagerCorrelationPair>();
  for (const p of block?.pairs ?? []) {
    pairMap.set([p.a, p.b].sort().join("|"), p);
  }
  const lookup = (a: string, b: string): ManagerCorrelationPair | undefined =>
    pairMap.get([a, b].sort().join("|"));

  const rows = funds.map(rowFund => ({
    fund: rowFund,
    cells: funds.map(colFund => {
      if (rowFund.code === colFund.code) {
        return {
          code: colFund.code,
          name: colFund.name,
          corr: 1,
          days: null,
          sampleShort: false,
          text: "—",
          title: `${rowFund.name}（自比）`,
          tone: "self" as const
        };
      }
      const pair = lookup(rowFund.code, colFund.code);
      return {
        code: colFund.code,
        name: colFund.name,
        corr: pair?.corr ?? null,
        days: pair?.days ?? null,
        sampleShort: pair?.sample_short ?? false,
        text: corrMatrixText(pair),
        title: corrMatrixTitle(pair, rowFund.name, colFund.name),
        tone: corrTone(pair?.corr) ?? ("none" as const)
      };
    })
  }));

  const pairs: CorrelationListPair[] = (block?.pairs ?? [])
    .map(p => ({
      a: p.a,
      b: p.b,
      nameA: nameOf(p.a),
      nameB: nameOf(p.b),
      corr: p.corr,
      days: p.days,
      sampleShort: p.sample_short,
      text: corrCellText(p),
      title: corrMatrixTitle(p, nameOf(p.a), nameOf(p.b)),
      tone: corrTone(p.corr) ?? ("none" as const),
      strength: corrStrengthLabel(p.corr)
    }))
    .sort((x, y) => (y.corr ?? -2) - (x.corr ?? -2));

  return { funds, rows, pairs };
}

/** 百分比（后端已给百分数，**不要再 ×100**） */
export function pctText(
  v: number | null | undefined,
  digits = 2,
  signed = false
): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const sign = signed && v > 0 ? "+" : "";
  return `${sign}${v.toFixed(digits)}%`;
}

/**
 * 集中度条形宽度百分比（#4041）：以**本段最大值为满格**，最小值保底 2%。
 *
 * 为什么不按 100% 净值归一：前十大合计通常在 10~40% 之间，按 100 归一会让所有柱子都
 * 缩成一小截，趋势的差别看不见。为什么不跨基金比较：不同基金满格对应的绝对占比不同，
 * 这条图的语义是「同一只基金自己的变化」，所以 max 只在本次序列内取。
 */
export function concentrationBarPercent(
  value: number | null | undefined,
  max: number | null | undefined
): number {
  if (value == null || !Number.isFinite(value)) return 0;
  const ceiling = max != null && Number.isFinite(max) && max > 0 ? max : 1;
  // 夹到 [2, 100]：max 非法时退化为 1 也不会把柱子撑到 1000%（那会让整行溢出）
  return Math.min(100, Math.max(2, Math.round((value / ceiling) * 100)));
}

/** 规模稀释双轴图的几何判定（纯函数）。 */
export interface TrendGeometry {
  /** 规模柱：从 0 基线起算，不从最小值归一 */
  assets: Array<{
    x: number;
    y: number;
    width: number;
    height: number;
    value: number | null;
  }>;
  /** α 折线分段：遇到缺失点**断开**，不跨缺口连线制造假趋势 */
  alphaSegments: string[];
  /** α=0 的中线 y 坐标 */
  zeroY: number;
  maxAssets: number;
  maxAlphaAbs: number;
}

/**
 * 把季频规模 + 滚动 α 映射到 SVG 坐标。
 *
 * 两条轴都钉在 0 基线上：规模柱从底部 0 起，α 折线以上下对称的 0 中线为基准。
 * 按最小值归一会让人把「规模从 2 亿涨到 7 亿」读成满格、把「α 从 −1% 到 +1%」
 * 读成剧烈翻转——两个都是视觉谎言。
 */
export function scaleTrendGeometry(
  points: Array<{
    net_assets: number | null;
    rolling_alpha_annual: number | null;
  }>,
  width = 600,
  height = 150
): TrendGeometry {
  const n = points.length;
  if (!n) {
    return {
      assets: [],
      alphaSegments: [],
      zeroY: height / 2,
      maxAssets: 0,
      maxAlphaAbs: 5
    };
  }
  const pad = 14;
  const plotW = Math.max(1, width - pad * 2);
  const plotH = Math.max(1, height - pad * 2);
  const step = n > 1 ? plotW / (n - 1) : 0;
  const barW = Math.max(4, Math.min(22, step * 0.55));
  const maxAssets = Math.max(
    0.01,
    ...points.map(p =>
      p.net_assets != null && Number.isFinite(p.net_assets) ? p.net_assets : 0
    )
  );
  const maxAlphaAbs = Math.max(
    5,
    ...points.map(p =>
      p.rolling_alpha_annual != null && Number.isFinite(p.rolling_alpha_annual)
        ? Math.abs(p.rolling_alpha_annual)
        : 0
    )
  );
  const zeroY = pad + plotH / 2;

  const assets = points.map((p, i) => {
    const x = pad + i * step - barW / 2;
    const value =
      p.net_assets != null && Number.isFinite(p.net_assets)
        ? p.net_assets
        : null;
    const h = value == null ? 0 : (value / maxAssets) * (plotH / 2);
    return { x, y: height - pad - h, width: barW, height: h, value };
  });

  const alphaSegments: string[] = [];
  let current: string[] = [];
  points.forEach((p, i) => {
    const a = p.rolling_alpha_annual;
    if (a == null || !Number.isFinite(a)) {
      if (current.length > 1) alphaSegments.push(current.join(" "));
      current = [];
      return;
    }
    const x = pad + i * step;
    const y = zeroY - (a / maxAlphaAbs) * (plotH / 2);
    current.push(
      `${current.length === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`
    );
  });
  if (current.length > 1) alphaSegments.push(current.join(" "));
  return { assets, alphaSegments, zeroY, maxAssets, maxAlphaAbs };
}
