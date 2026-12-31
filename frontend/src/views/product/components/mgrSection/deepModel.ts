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
  "比较基准为偏股混合型基金指数；成长还是价值看大盘成长指数与大盘价值指数的走势差，大小盘看万得微盘股指数（均已校正股息影响）；α 与象限都按这套口径计算。";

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

/** 三条风格敏感度的中文名（顺序即展示序：市场基准 → 小盘倾向 → 成长倾向） */
export const FACTOR_LABELS: Array<{ key: string; label: string }> = [
  { key: "market", label: "市场基准" },
  { key: "size", label: "小盘倾向" },
  { key: "style", label: "成长倾向" }
];

/**
 * 每条敏感度的左右方向提示 + 悬停说明。
 *
 * 数字本身没有方向语义：用户看到 `0.35` 不知道该读「偏小盘」还是「偏大盘」，
 * 也分不清正负方向代表什么。把两端含义直接写在条旁边，比堆一段回归公式有用。
 */
export const FACTOR_DIRECTION_HINTS: Record<
  string,
  { left: string; right: string; tip: string }
> = {
  market: {
    left: "联动弱",
    right: "联动强",
    tip: "衡量基金跟随偏股混合型基金指数整体涨跌的程度。接近 1 表示与同类平均同步；明显大于 1 表示波动更大，明显小于 1 表示更抗跌或更独立。"
  },
  size: {
    left: "偏大盘",
    right: "偏小盘",
    tip: "衡量基金相对偏大盘还是偏小盘。正数表示更偏小盘股，负数表示更偏大盘股，0 附近表示大小盘较均衡。"
  },
  style: {
    left: "偏价值",
    right: "偏成长",
    tip: "衡量基金相对偏成长还是偏价值。正数表示更偏成长股，负数表示更偏价值股，0 附近表示成长与价值较均衡。"
  }
};

/**
 * 把后端下发的 `basis` / `note` 里的内部行话翻成普通话（用于悬停说明）。
 *
 * 后端历史上把回归里的参照指数叫「腿」，也会在字符串里留 `**` 强调符号；
 * 这些都不该出现在用户眼前。这里统一兜底替换，避免漏一个就露出来。
 */
export function plainBasisText(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .replace(/\*\*/g, "")
    .replace(/成长价值腿/g, "成长价值参照")
    .replace(/风格腿/g, "风格参照")
    .replace(/小盘腿/g, "小盘参照")
    .replace(/市场腿/g, "市场基准")
    .replace(/成长腿/g, "成长参照")
    .replace(/市值腿/g, "市值参照")
    .replace(/因子腿/g, "风格因子")
    .replace(/指数腿/g, "参照指数")
    .replace(/两腿/g, "两类参照")
    .replace(/腿/g, "参照");
}

/** 结论判据卡片的主数值与副说明（把后端 `t=0.94，α=+10.49%` 这类串翻译成可读形态） */
export interface RuleMetricText {
  value: string;
  caption: string;
}

export function ruleMetricText(rule: {
  key: string;
  available: boolean;
  observed?: string | null;
  reason?: string | null;
}): RuleMetricText {
  if (!rule.available) {
    return { value: "暂缺数据", caption: rule.reason || "暂无法评估" };
  }
  const obs = rule.observed || "";
  if (rule.key === "alpha_significance") {
    const m = /α=([+-]?\d+(?:\.\d+)?)%/.exec(obs);
    return { value: m ? `${m[1]}%` : obs || "—", caption: "年化超额" };
  }
  if (rule.key === "regime_tailwind") {
    const win = /胜率\s*([\d.]+)%/.exec(obs);
    const months = /（(\d+)\s*个月）/.exec(obs);
    return {
      value: win ? `${win[1]}%` : obs || "—",
      caption: months ? `历史胜率 · ${months[1]} 个月` : "当前环境历史胜率"
    };
  }
  if (rule.key === "size_not_overloaded") {
    const pct = /分位\s*(\d+(?:\.\d+)?)%/.exec(obs);
    const pool = /池\s*(\d+)\s*只/.exec(obs);
    return {
      value: pct ? `${pct[1]}%` : obs || "—",
      caption: pool ? `规模分位 · 同类 ${pool[1]} 只` : "同类规模分位"
    };
  }
  if (rule.key === "no_redemption_feedback") {
    const sub = /净申购\s*([\d.]+)%/.exec(obs);
    const redeem = /净赎回\s*([+-]?[\d.]+)%/.exec(obs);
    const q = /近\s*(\d+)\s*季/.exec(obs)?.[1] || "2";
    if (sub) return { value: `${sub[1]}%`, caption: `近 ${q} 季净申购` };
    if (redeem) return { value: `${redeem[1]}%`, caption: `近 ${q} 季净赎回` };
    return { value: obs || "—", caption: "份额申赎变动" };
  }
  return { value: obs || "—", caption: "实测值" };
}

const RULE_CRITERION_TIPS: Record<string, string> = {
  alpha_significance:
    "年化超额大于 0，且统计显著性指标 t 不低于 2（t 越高，越能排除是碰巧赚到的）",
  regime_tailwind: "当前所处的风格环境下，历史跑赢比较基准的月份占比不低于 60%",
  size_not_overloaded:
    "管理规模在同类市值档基金池中的分位低于 80（超过 80 说明规模在同档里偏大）",
  no_redemption_feedback:
    "近两季净赎回不超过期初份额的 20%（净申购代表份额增加，不算赎回压力）"
};

/** 判据阈值的人话说明（悬停用）；未知 key 回落后端原文 */
export function ruleCriterionTip(rule: {
  key: string;
  criterion?: string | null;
}): string {
  return RULE_CRITERION_TIPS[rule.key] || rule.criterion || "";
}

/** 2×2 象限的展示顺序：行=小盘/大盘，列=成长/价值 */
export const QUADRANT_GRID_ORDER: string[] = [
  "growth_small",
  "value_small",
  "growth_large",
  "value_large"
];

/** 按 2×2 网格顺序重排象限格；缺的格补 `null`（模板渲染占位，不留空洞） */
export function orderedQuadrantCells<T extends { key: string }>(
  cells: T[] | null | undefined
): Array<T | null> {
  const list = cells || [];
  return QUADRANT_GRID_ORDER.map(key => list.find(c => c.key === key) ?? null);
}

/** 市值档占比条的一段（按 A 股仓位归一；微盘合并中证2000与其余小市值） */
export interface CapShareSegment {
  key: string;
  label: string;
  value: number;
  percent: number;
}

export function capShareSegments(
  shares: Record<string, number> | null | undefined
): CapShareSegment[] {
  if (!shares) return [];
  const hasMicroSplit = shares.micro2000 != null || shares.micro_out != null;
  const defs = [
    { key: "large", label: "大盘", raw: Number(shares.large) || 0 },
    { key: "mid", label: "中盘", raw: Number(shares.mid) || 0 },
    { key: "small", label: "小盘", raw: Number(shares.small) || 0 },
    {
      key: "micro",
      label: "微盘",
      raw: hasMicroSplit
        ? (Number(shares.micro2000) || 0) + (Number(shares.micro_out) || 0)
        : Number(shares.micro) || 0
    }
  ].filter(d => d.raw > 0);
  const total = defs.reduce((sum, d) => sum + d.raw, 0);
  if (total <= 0) return [];
  return defs.map(d => ({
    key: d.key,
    label: d.label,
    value: Math.round(d.raw * 10) / 10,
    percent: (d.raw / total) * 100
  }));
}

/** 持仓披露口径的中文名（后端 `top10` / `full` 不应直接出现在页面上） */
export function holdingBasisLabel(basis: string | null | undefined): string {
  if (basis === "top10") return "季报前十大";
  if (basis === "full") return "全量披露";
  return basis || "—";
}

/** 深跌锚点阈值文案：`-0.35` → `回撤首次超过 35% 后` */
export function anchorThresholdText(
  threshold: number | null | undefined
): string {
  if (threshold == null || !Number.isFinite(threshold)) return "深跌之后";
  const pct = Math.abs(threshold * 100);
  const digits = Number.isInteger(pct) ? 0 : 1;
  return `回撤首次超过 ${pct.toFixed(digits)}% 后`;
}

/** 规模与申赎卡（份额变动）的标题 / 数值 / 单位 / 副文案 */
export interface ScaleFlowCard {
  title: string;
  value: string;
  unit: string;
  caption: string;
}

export function scaleFlowCard(
  redeem:
    | {
        available: boolean;
        ratio: number | null;
        quarters: number;
        reason: string | null;
      }
    | null
    | undefined
): ScaleFlowCard {
  if (!redeem?.available || redeem.ratio == null) {
    return {
      title: "份额变动",
      value: "--",
      unit: "",
      caption: redeem?.reason || "暂无数据"
    };
  }
  const abs = Math.abs(redeem.ratio).toFixed(1);
  const isInflow = redeem.ratio < 0;
  return {
    title: isInflow
      ? `近 ${redeem.quarters} 季净申购`
      : `近 ${redeem.quarters} 季净赎回`,
    value: abs,
    unit: "%",
    caption: "相对期初份额"
  };
}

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
 * 四格里「最适应」的那一格：仅在样本充足且月均超额为正时取最高者。
 * 不适应阈值尚未定，不臆造负向标记；全负或全稀疏时返回 null（诚实降级）。
 */
export function bestQuadrantKey(
  cells: Array<ManagerQuadrantCell | null> | undefined
): string | null {
  const eligible = (cells || []).filter(
    (c): c is ManagerQuadrantCell =>
      !!c &&
      !quadrantSparse(c) &&
      c.mean_excess != null &&
      Number.isFinite(c.mean_excess) &&
      c.mean_excess > 0
  );
  if (!eligible.length) return null;
  return eligible.reduce((a, b) =>
    (b.mean_excess ?? 0) > (a.mean_excess ?? 0) ? b : a
  ).key;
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
  /** α 节点坐标：与折线同源，保证「有数必有点」 */
  alphaDots: Array<{ x: number; y: number; value: number }>;
  /** 每期图上可读数字的标注坐标：中心 x、柱顶 y、α 点 y，与柱/线同源 */
  labels: Array<{
    index: number;
    cx: number;
    barY: number | null;
    alphaY: number | null;
    netAssets: number | null;
    alpha: number | null;
  }>;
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
      alphaDots: [],
      labels: [],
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
  const alphaDots: TrendGeometry["alphaDots"] = [];
  const labels: TrendGeometry["labels"] = [];
  let current: string[] = [];
  points.forEach((p, i) => {
    const a = p.rolling_alpha_annual;
    const cx = pad + i * step;
    const bar = assets[i];
    const alphaValid = a != null && Number.isFinite(a);
    const alphaY = alphaValid ? zeroY - (a / maxAlphaAbs) * (plotH / 2) : null;
    labels.push({
      index: i,
      cx,
      barY: bar.value == null ? null : bar.y,
      alphaY,
      netAssets: bar.value,
      alpha: alphaValid ? a : null
    });
    if (!alphaValid) {
      if (current.length > 1) alphaSegments.push(current.join(" "));
      current = [];
      return;
    }
    alphaDots.push({ x: cx, y: alphaY!, value: a });
    current.push(
      `${current.length === 0 ? "M" : "L"}${cx.toFixed(1)},${alphaY!.toFixed(1)}`
    );
  });
  if (current.length > 1) alphaSegments.push(current.join(" "));
  return {
    assets,
    alphaSegments,
    alphaDots,
    labels,
    zeroY,
    maxAssets,
    maxAlphaAbs
  };
}
