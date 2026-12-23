// 指数衍生信号 / ETF 跟踪偏离的**纯函数层**（#1944）。
//
// 为什么抽出来：格式化、降级判定、档位文案都是「改数字口径要在模板里找」的地方；
// 抽成具名函数后，「缺数一律 —」「分位档位阈值」「三层可加」这些契约有单测兜底。
import type {
  DcaLegResult,
  EtfTrackingResult,
  IndexDcaBacktestBlock,
  IndexErpBlock,
  IndexSignalsResult,
  IndexTrendPositionBlock
} from "@/api/products";

export const DASH = "—";

/** 百分数文本：null → 「—」；正数补 `+`（0 不补） */
export function pctText(value: number | null, signed = true): string {
  if (value == null) return DASH;
  const sign = signed && value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

/** 分位文本：null → 「—」（分位 0 与「样本不足」语义相反，不可混） */
export function percentileText(value: number | null): string {
  return value == null ? DASH : `${value.toFixed(1)}%`;
}

/** 分位语言化档位：只给中性描述，不含操作含义 */
export function percentileHint(value: number | null): string {
  if (value == null) return "";
  if (value >= 70) return "偏高";
  if (value <= 30) return "偏低";
  return "中性";
}

export interface ErpView {
  available: boolean;
  reason: string;
  valueText: string;
  percentileText: string;
  hint: string;
  caveat: string;
}

/** ERP 块视图：可用 → 数值 + 分位；不可用 → 只给原因（不摆空壳数字） */
export function erpView(block: IndexErpBlock): ErpView {
  if (!block.available) {
    return {
      available: false,
      reason: block.reason ?? "该指数暂无 ERP 数据",
      valueText: DASH,
      percentileText: DASH,
      hint: "",
      caveat: ""
    };
  }
  return {
    available: true,
    reason: "",
    valueText: pctText(block.erp_pct, false),
    percentileText: percentileText(block.percentile),
    hint: percentileHint(block.percentile),
    caveat: block.caveats?.[0] ?? ""
  };
}

export interface DcaLegView {
  investedText: string;
  finalText: string;
  returnText: string;
}

function legView(leg: DcaLegResult | null): DcaLegView {
  if (!leg) {
    return { investedText: DASH, finalText: DASH, returnText: DASH };
  }
  return {
    investedText: `${leg.invested.toFixed(0)} 元`,
    finalText: `${leg.final_value.toFixed(0)} 元`,
    returnText: pctText(leg.return_pct)
  };
}

export interface DcaView {
  available: boolean;
  reason: string;
  spanText: string;
  flat: DcaLegView;
  tiered: DcaLegView;
  multiplierText: string;
  caveat: string;
}

/** 定投回测视图：两组同起同止（缺失 → 全「—」，不补 0） */
export function dcaView(block: IndexDcaBacktestBlock): DcaView {
  const rule = block.multiplier_rule;
  const multiplierText = `分位 <${rule.low_percentile}% 投 ${rule.low} 倍 · >${rule.high_percentile}% 投 ${rule.high} 倍 · 其余 ${rule.mid} 倍`;
  if (!block.available) {
    return {
      available: false,
      reason: block.reason ?? "该指数暂无定投回测数据",
      spanText: "",
      flat: legView(null),
      tiered: legView(null),
      multiplierText,
      caveat: ""
    };
  }
  const spanText =
    block.start_date && block.end_date
      ? `${block.start_date} ~ ${block.end_date} · ${block.months} 期`
      : "";
  return {
    available: true,
    reason: "",
    spanText,
    flat: legView(block.flat),
    tiered: legView(block.tiered),
    multiplierText,
    caveat: block.caveats?.[0] ?? ""
  };
}

export interface DrawdownView {
  available: boolean;
  reason: string;
  valueText: string;
  metaText: string;
}

/** 回撤位置视图：距近 1 年最高点的距离（客观事实） */
export function drawdownView(
  block: IndexSignalsResult["drawdown_position"]
): DrawdownView {
  if (!block.available) {
    return {
      available: false,
      reason: block.reason ?? "该指数暂无日线序列",
      valueText: DASH,
      metaText: ""
    };
  }
  const meta: string[] = [];
  if (block.high_date)
    meta.push(`近 1 年最高 ${block.high_close ?? DASH}（${block.high_date}）`);
  if (block.close != null) meta.push(`最新 ${block.close}`);
  return {
    available: true,
    reason: "",
    valueText: pctText(block.drawdown_from_high_pct),
    metaText: meta.join(" · ")
  };
}

export interface MomentumRow {
  key: string;
  label: string;
  valueText: string;
}

export interface MaRowView {
  window: number;
  label: string;
  deviationText: string;
  maText: string;
  available: boolean;
  reason: string;
}

export interface TrendPositionView {
  available: boolean;
  reason: string;
  momentumRows: MomentumRow[];
  maRows: MaRowView[];
}

/** 均线窗口标签：与后端 MA_WINDOWS（20/60/120 交易日）对齐 */
const MA_LABELS: Record<number, string> = {
  20: "20 日",
  60: "60 日",
  120: "120 日"
};

/** 趋势位置视图：动量三点 + 三档均线偏离（缺数一律「—」，不补 0） */
export function trendPositionView(
  block: IndexTrendPositionBlock | undefined
): TrendPositionView {
  if (!block) {
    return {
      available: false,
      reason: "暂无该指数趋势位置数据",
      momentumRows: [],
      maRows: []
    };
  }
  // 整块不可用时一律「—」：不拿残留字段摆空壳数字（与 erpView / dcaView 同口径）
  const momentumRows: MomentumRow[] = [
    {
      key: "m3",
      label: "近 3 月",
      valueText: block.available ? pctText(block.momentum?.m3 ?? null) : DASH
    },
    {
      key: "m6",
      label: "近 6 月",
      valueText: block.available ? pctText(block.momentum?.m6 ?? null) : DASH
    },
    {
      key: "y1",
      label: "近 1 年",
      valueText: block.available ? pctText(block.momentum?.y1 ?? null) : DASH
    }
  ];
  const maRows: MaRowView[] = (block.ma ?? []).map(row => ({
    window: row.window,
    label: MA_LABELS[row.window] ?? `${row.window} 日`,
    deviationText: row.available ? pctText(row.deviation_pct) : DASH,
    maText: row.available && row.ma != null ? row.ma.toFixed(2) : DASH,
    available: row.available,
    reason: row.reason ?? ""
  }));
  return {
    available: block.available,
    reason: block.reason ?? "暂无该指数日线点位序列",
    momentumRows,
    maRows
  };
}

/** 指数衍生信号整体的口径说明（进问号，不铺正文） */
export function signalsInfo(data: IndexSignalsResult | null): string {
  if (!data) return "";
  const parts = [
    data.erp.age_note ?? "",
    ...(data.erp.caveats ?? []),
    ...(data.dca_backtest.caveats ?? []),
    ...(data.trend_position?.caveats ?? []),
    data.disclaimer
  ];
  return parts.filter(Boolean).join(" ");
}

// ── ETF 跟踪偏离 ────────────────────────────────────────────────────────

export interface TrackingRow {
  key: string;
  label: string;
  value: string;
}

/** 单层文本（百分点）：null → 「—」 */
export function ppText(value: number | null): string {
  return value == null ? DASH : `${value > 0 ? "+" : ""}${value.toFixed(2)}pp`;
}

export interface TrackingView {
  available: boolean;
  reason: string;
  rows: TrackingRow[];
  spanText: string;
  caveat: string;
}

/** 三层拆解视图：三层可加（费率拖累 + 残差 + 折溢价扰动 = 场内价偏离） */
export function trackingView(result: EtfTrackingResult): TrackingView {
  const block = result.tracking;
  const caveat = block.caveats?.[0] ?? "";
  if (!block.available) {
    return {
      available: false,
      reason: block.reason ?? "暂无跟踪偏离数据",
      rows: [],
      spanText: "",
      caveat
    };
  }
  const rows: TrackingRow[] = [
    {
      key: "total",
      label: "场内价偏离",
      value: ppText(block.total_deviation_pp)
    },
    { key: "nav", label: "净值偏离", value: ppText(block.nav_deviation_pp) },
    { key: "fee", label: "费率拖累", value: ppText(block.fee_drag_pp) },
    { key: "residual", label: "残差", value: ppText(block.residual_pp) },
    {
      key: "premium",
      label: "折溢价扰动",
      value: ppText(block.premium_noise_pp)
    }
  ];
  const spanText =
    block.start_date && block.end_date
      ? `${block.start_date} ~ ${block.end_date}（${block.days} 天）`
      : "";
  return {
    available: true,
    reason: "",
    rows,
    spanText,
    caveat
  };
}

/** 折溢价率视图：缺数 → 「—」+ reason */
export function premiumView(result: EtfTrackingResult): {
  available: boolean;
  reason: string;
  valueText: string;
} {
  const block = result.premium;
  if (!block.available) {
    return {
      available: false,
      reason: block.reason ?? "折溢价率暂不可用",
      valueText: DASH
    };
  }
  return {
    available: true,
    reason: "",
    valueText: pctText(block.premium_pct)
  };
}

/** 联接层损耗视图：联接基金 vs ETF 的年化费率差（pp） */
export function feederView(result: EtfTrackingResult): {
  available: boolean;
  reason: string;
  gapText: string;
  metaText: string;
} {
  const block = result.feeder;
  if (!block.available) {
    return {
      available: false,
      reason: block.reason ?? "联接层费率差暂不可用",
      gapText: DASH,
      metaText: ""
    };
  }
  const meta: string[] = [];
  if (block.feeder_annual_fee_pct != null) {
    meta.push(`联接 ${block.feeder_annual_fee_pct.toFixed(2)}%/年`);
  }
  if (block.etf_annual_fee_pct != null) {
    meta.push(`ETF ${block.etf_annual_fee_pct.toFixed(2)}%/年`);
  }
  return {
    available: true,
    reason: "",
    gapText: ppText(block.fee_gap_pp),
    metaText: meta.join(" · ")
  };
}

/** 跟踪偏离整体的口径说明（进问号） */
export function trackingInfo(result: EtfTrackingResult | null): string {
  if (!result) return "";
  const parts = [
    result.tracking.age_note ?? "",
    ...(result.tracking.caveats ?? []),
    ...(result.feeder.caveats ?? []),
    ...(result.caveats ?? []),
    result.disclaimer
  ];
  return parts.filter(Boolean).join(" ");
}
