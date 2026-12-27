/**
 * 基金体检证据卡展示模型（#1942）：纯函数，后端口径不在前端二次推导。
 *
 * 所有 null 一律渲染为「—」；`available=false` 时显示后端给出的 reason，
 * 不把「未获取」说成 0。
 */
import type { FundDiagnosisResult, FundDiagnosisLayer } from "@/api/products";
import { formatPercent } from "@/utils/format";
import { redeemFeeLadder } from "./fundFeeFormat";

export const DASH = "—";

/** 展示模型的入参别名：所有纯函数都吃整个诊断结果，命名避免逐处重复长类型 */
export type FundDiagnosisSource = FundDiagnosisResult;

const pct = (value: number | null | undefined, digits = 2): string =>
  value == null ? DASH : `${value.toFixed(digits)}%`;

const pp = (value: number | null | undefined, digits = 1): string =>
  value == null ? DASH : `${value > 0 ? "+" : ""}${value.toFixed(digits)}pp`;

export interface DiagnosisSummary {
  count: number;
  text: string;
}

export function diagnosisSummary(data: FundDiagnosisResult): DiagnosisSummary {
  const block = data.red_flags;
  if (!block.available) {
    return { count: 0, text: block.reason ?? "体检数据暂不可用" };
  }
  const count = block.items.length;
  if (count === 0) {
    return { count: 0, text: "未触发本地可算红旗信号" };
  }
  return { count, text: `${count} 项信号：${block.items[0].title}` };
}

export interface RedeemLadderRow {
  rate: string;
  condition: string;
}

export function redeemLadderRows(data: FundDiagnosisResult): RedeemLadderRow[] {
  const rows = (data.fee_ledger.redeem ?? []).map(tier => ({
    start_day: tier.start_day ?? 0,
    end_day: tier.end_day ?? null,
    rate: tier.rate ?? 0
  }));
  return redeemFeeLadder(rows).map(row => ({
    rate: row.rate,
    condition: row.condition
  }));
}

export function levelLabel(level: "high" | "mid" | "low"): string {
  return level === "high" ? "高" : level === "mid" ? "中" : "低";
}

/** 一条「本基金 vs 基准参考」双条对比（仓位 / CR10 共用同一几何） */
export interface LayerBarView {
  key: "position" | "concentration";
  title: string;
  available: boolean;
  reason: string | null;
  /** 本基金值（%），null = 缺数（渲染「—」，不补 0） */
  fundPct: number | null;
  fundText: string;
  /** 基准参考值（%） */
  refPct: number | null;
  refText: string;
  /** 轨道满刻度的上限（%，两条共用同一标尺才有可比性） */
  scalePct: number;
  fundWidthPct: number;
  refWidthPct: number;
  /** 参考线位置（%）：把基准参考画在本基金条上，一眼看出差在哪 */
  refMarkerPct: number;
  deviationText: string;
  verdict: string | null;
  /** 口径说明（进问号）：证明「类别中枢近似、不是合同条款」 */
  basisNote: string;
}

const barWidth = (value: number | null, scale: number): number => {
  if (value == null || !Number.isFinite(value) || scale <= 0) return 0;
  return Math.max(0, Math.min(100, (value / scale) * 100));
};

function scaleFor(a: number | null, b: number | null): number {
  const max = Math.max(a ?? 0, b ?? 0);
  if (max <= 0) return 100;
  // 满刻度留 15% 余量，避免满格条紧贴轨道右缘
  return Math.min(100, Math.max(20, Math.ceil(max * 1.15)));
}

/**
 * 仓位 / 集中度两层 → 双条对比模型（#1941 设计意见：双条 + 0 起点标尺 + 参考线）。
 *
 * 两层的 `deviation_pct` / `verdict` 全部**原样取后端**，前端不二次判定；
 * 缺数时 `fundPct = null`（渲染「—」），条宽 0，不拿 0 冒充。
 */
export function benchmarkBarViews(data: FundDiagnosisResult): LayerBarView[] {
  const layers = data.benchmark_deviation.layers;
  const make = (
    key: "position" | "concentration",
    title: string,
    layer: FundDiagnosisLayer,
    fundAbs: number | null | undefined,
    refAbs: number | null | undefined,
    basisNote: string
  ): LayerBarView => {
    const fundPct = layer.available && fundAbs != null ? fundAbs : null;
    const refPct = layer.available && refAbs != null ? refAbs : null;
    const scale = scaleFor(fundPct, refPct);
    return {
      key,
      title,
      available: layer.available,
      reason: layer.reason,
      fundPct,
      fundText: pct(fundPct),
      refPct,
      refText: pct(refPct),
      scalePct: scale,
      fundWidthPct: barWidth(fundPct, scale),
      refWidthPct: barWidth(refPct, scale),
      refMarkerPct: barWidth(refPct, scale),
      deviationText: layer.available ? pp(layer.deviation_pct) : DASH,
      verdict: layer.verdict ?? null,
      basisNote
    };
  };
  return [
    make(
      "position",
      "仓位偏离",
      layers.position,
      layers.position.fund_equity_pct,
      layers.position.benchmark_equity_pct,
      "本基金股票仓位取最新报告期披露值；参考值是同类产品的权益仓位中枢近似，不是基金合同条款。"
    ),
    make(
      "concentration",
      "个股集中度",
      layers.concentration,
      layers.concentration.fund_cr10_pct,
      layers.concentration.benchmark_cr10_ref_pct,
      "CR10 为该报告期披露口径下的前十大持仓占比；参考值为宽基成分集中度的通用近似，不是合同条款。"
    )
  ];
}

/** 超额与稳定性层的三格 KPI（跟踪误差 / 信息比率 / 年化超额） */
export interface TrackingKpiView {
  key: string;
  label: string;
  value: string;
}

export interface TrackingLayerView {
  available: boolean;
  reason: string | null;
  kpis: TrackingKpiView[];
  intervalExcessText: string;
  basisNote: string;
}

export function trackingLayerView(
  data: FundDiagnosisResult
): TrackingLayerView {
  const layer = data.benchmark_deviation.layers.tracking;
  const kpis: TrackingKpiView[] = [
    {
      key: "te",
      label: "年化跟踪误差",
      value: pct(layer.tracking_error_annual)
    },
    {
      key: "ir",
      label: "信息比率",
      value:
        layer.information_ratio == null
          ? DASH
          : layer.information_ratio.toFixed(2)
    },
    {
      key: "excess",
      label: "年化超额",
      value: pct(layer.excess_return)
    }
  ];
  return {
    available: layer.available,
    reason: layer.reason,
    kpis: layer.available ? kpis : [],
    intervalExcessText: pp(layer.interval_excess_pct, 2),
    basisNote:
      "基于类别代理基准与共同交易日对齐计算；不解析合同业绩比较基准文本，合同基准原文只在标题问号里展示。"
  };
}

/** 情景分布：三点标尺 + 亏损概率（不画完整直方图） */
export interface ScenarioBandView {
  available: boolean;
  reason: string | null;
  p5Text: string;
  p50Text: string;
  p95Text: string;
  lossProbabilityText: string;
  paramsText: string;
  /** 正文只留一句（≤2 行）；其余 caveats 进问号 */
  caveat: string | null;
  /** 其余 caveats 的口径全文（null = 没有可进问号的） */
  caveatTip: string | null;
  /** 三点标尺上各刻度的位置（0~100），缺数时为 null */
  p5LeftPct: number | null;
  p50LeftPct: number | null;
  p95LeftPct: number | null;
  spanWidthPct: number | null;
}

/**
 * 情景段的口径问号文案（design.md「口径说明放哪儿」）：
 * 正文只留第一条 caveat（一句 ≤2 行），其余 + age_note 进问号，信息不丢。
 */
function caveatTipOf(
  block: FundDiagnosisResult["scenario"] | undefined
): string | null {
  if (!block) return null;
  const rest = (block.caveats ?? []).slice(1);
  const parts = [...rest];
  if (block.age_note) parts.push(block.age_note);
  return parts.length ? parts.join(" ") : null;
}

export function scenarioBandView(data: FundDiagnosisResult): ScenarioBandView {
  const block = data.scenario;
  const empty: ScenarioBandView = {
    available: false,
    reason: block?.reason ?? "情景分布暂不可用",
    p5Text: DASH,
    p50Text: DASH,
    p95Text: DASH,
    lossProbabilityText: DASH,
    paramsText: DASH,
    caveat: null,
    caveatTip: null,
    p5LeftPct: null,
    p50LeftPct: null,
    p95LeftPct: null,
    spanWidthPct: null
  };
  if (!block || !block.available || !block.percentiles_pct) return empty;
  const { p5, p50, p95 } = block.percentiles_pct;
  const lo = Math.min(p5, -1);
  const hi = Math.max(p95, 1);
  const range = hi - lo || 1;
  const at = (v: number): number => ((v - lo) / range) * 100;
  return {
    available: true,
    reason: null,
    p5Text: pct(p5),
    p50Text: pct(p50),
    p95Text: pct(p95),
    lossProbabilityText:
      block.loss_probability_pct == null
        ? DASH
        : `${block.loss_probability_pct.toFixed(1)}%`,
    paramsText: `未来 ${block.horizon_days} 个交易日 · ${block.block_days} 日块重采样 · ${block.simulations} 条路径 · ${block.sample_returns} 个日收益样本`,
    caveat: block.caveats?.[0] ?? null,
    caveatTip: caveatTipOf(block),
    p5LeftPct: at(p5),
    p50LeftPct: at(p50),
    p95LeftPct: at(p95),
    spanWidthPct: at(p95) - at(p5)
  };
}

/** 费用账：年度成本明细（管理 / 托管 / 销售服务）+ A/C 平衡 + 7 天惩罚 */
export interface AnnualCostRow {
  key: string;
  label: string;
  value: string;
}

export interface FeeLedgerView {
  available: boolean;
  reason: string | null;
  ladder: RedeemLadderRow[];
  /** 7 天惩罚档（在阶梯里高亮的那一行） */
  penaltyCondition: string | null;
  penaltyText: string | null;
  acBalanceText: string;
  /** A/C 平衡公式是否成立（false = 该份额无申购费或无销售服务费，应写「不适用」而非「—」） */
  acBalanceApplicable: boolean;
  acBalanceReason: string | null;
  annualRows: AnnualCostRow[];
  annualTotalText: string;
  annualReason: string | null;
}

export function feeLedgerView(data: FundDiagnosisResult): FeeLedgerView {
  const fee = data.fee_ledger;
  if (!fee.available) {
    // 整块不可用：只给原因，不给阶梯与金额（缺数不补 0、不摆空壳行）
    return {
      available: false,
      reason: fee.reason ?? "暂无费率数据",
      ladder: [],
      penaltyCondition: null,
      penaltyText: null,
      acBalanceText: DASH,
      acBalanceApplicable: true,
      acBalanceReason: null,
      annualRows: [],
      annualTotalText: DASH,
      annualReason: null
    };
  }
  const short = fee.short_term_redeem;
  const ac = fee.ac_balance;
  const annual = fee.annual_cost;
  const rows: AnnualCostRow[] = [
    {
      key: "management",
      label: "管理费",
      value: pct(annual.management_fee_pct)
    },
    { key: "custody", label: "托管费", value: pct(annual.custody_fee_pct) },
    {
      key: "sales_service",
      label: "销售服务费",
      value: pct(annual.sales_service_fee_pct)
    }
  ];
  return {
    available: true,
    reason: null,
    ladder: redeemLadderRows(data),
    penaltyCondition:
      short.available && short.applies
        ? `不足 ${short.threshold_days} 天`
        : null,
    penaltyText:
      short.available && short.applies ? formatPercent(short.rate ?? 0) : null,
    /* 三种态必须分开渲染，混成一个「—」会让「本来不成立」看起来像「数据没同步」：
       - 算得出 → 「365 天」
       - 公式不成立（A 类无销售服务费 / C 类无申购费）→ 「不适用」
       - 缺数据 → 「—」+ 问号说明原因 */
    acBalanceText:
      ac.available && ac.balance_days != null
        ? `${ac.balance_days} 天`
        : ac.applicable === false
          ? "不适用"
          : DASH,
    acBalanceApplicable: ac.applicable !== false,
    acBalanceReason: ac.available ? null : (ac.reason ?? null),
    annualRows: annual.available
      ? rows
      : rows.map(r => ({ ...r, value: DASH })),
    annualTotalText:
      annual.available && annual.total_annual_rate_pct != null
        ? pct(annual.total_annual_rate_pct)
        : DASH,
    annualReason: annual.available ? null : (annual.reason ?? null)
  };
}

/** 四段标签条（#1941 设计意见：摘要条 + 四段标签条 + 单段证据卡） */
export type DiagnosisTab = "flags" | "deviation" | "fee" | "scenario";

export interface DiagnosisTabItem {
  key: DiagnosisTab;
  label: string;
  /** 该段是否有可用数据（false 时标签仍可点，卡内显示后端 reason） */
  available: boolean;
}

export function diagnosisTabs(
  data: FundDiagnosisResult | null
): DiagnosisTabItem[] {
  return [
    {
      key: "flags",
      label: "红旗信号",
      available: Boolean(data?.red_flags?.available)
    },
    {
      key: "deviation",
      label: "偏离三层",
      available: Boolean(data?.benchmark_deviation?.available)
    },
    {
      key: "fee",
      label: "持有成本",
      available: Boolean(data?.fee_ledger?.available)
    },
    {
      key: "scenario",
      label: "情景分布",
      available: Boolean(data?.scenario?.available)
    }
  ];
}
