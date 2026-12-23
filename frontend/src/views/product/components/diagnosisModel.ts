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

export interface DiagnosisLayerView {
  key: "position" | "concentration" | "tracking";
  title: string;
  available: boolean;
  reason: string | null;
  lines: string[];
}

function positionLines(layer: FundDiagnosisLayer): string[] {
  return [
    `股票仓位 ${pct(layer.fund_equity_pct)} · 基准参考 ${pct(layer.benchmark_equity_pct)}`,
    `偏离 ${pp(layer.deviation_pct)}${layer.verdict ? ` · ${layer.verdict}` : ""}`
  ];
}

function concentrationLines(layer: FundDiagnosisLayer): string[] {
  const lines = [
    `CR10 ${pct(layer.fund_cr10_pct)} · 宽基参考 ${pct(layer.benchmark_cr10_ref_pct)}`,
    `偏离 ${pp(layer.deviation_pct)}${layer.verdict ? ` · ${layer.verdict}` : ""}`
  ];
  if (layer.basis_label || layer.report_period) {
    lines.push(
      `口径：${layer.basis_label ?? DASH}${layer.report_period ? `（${layer.report_period}）` : ""}`
    );
  }
  return lines;
}

function trackingLines(layer: FundDiagnosisLayer): string[] {
  return [
    `年化跟踪误差 ${pct(layer.tracking_error_annual)} · 信息比率 ${layer.information_ratio == null ? DASH : layer.information_ratio.toFixed(2)}`,
    `累计超额 ${pp(layer.interval_excess_pct, 2)} · 年化超额 ${pct(layer.excess_return)}`
  ];
}

export function benchmarkLayerViews(
  data: FundDiagnosisResult
): DiagnosisLayerView[] {
  const layers = data.benchmark_deviation.layers;
  const make = (
    key: DiagnosisLayerView["key"],
    title: string,
    layer: FundDiagnosisLayer,
    builder: (l: FundDiagnosisLayer) => string[]
  ): DiagnosisLayerView => ({
    key,
    title,
    available: layer.available,
    reason: layer.reason,
    lines: layer.available ? builder(layer) : []
  });
  return [
    make("position", "仓位偏离", layers.position, positionLines),
    make(
      "concentration",
      "个股集中度",
      layers.concentration,
      concentrationLines
    ),
    make("tracking", "超额与稳定性", layers.tracking, trackingLines)
  ];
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

export function feeLedgerLines(data: FundDiagnosisResult): string[] {
  const fee = data.fee_ledger;
  if (!fee.available) return [fee.reason ?? "暂无费率数据"];
  const lines: string[] = [];
  const short = fee.short_term_redeem;
  if (short.available) {
    lines.push(
      short.applies
        ? `持有不足 ${short.threshold_days} 天：赎回费 ${formatPercent(short.rate ?? 0)}`
        : `持有不足 ${short.threshold_days} 天：无惩罚性赎回费`
    );
  } else if (short.reason) {
    lines.push(short.reason);
  }
  lines.push(
    fee.ac_balance.available && fee.ac_balance.balance_days != null
      ? `A/C 平衡天数：${fee.ac_balance.balance_days} 天`
      : `A/C 平衡天数：${fee.ac_balance.reason ?? DASH}`
  );
  const annual = fee.annual_cost;
  lines.push(
    annual.available && annual.total_annual_rate_pct != null
      ? `年度持有成本：${pct(annual.total_annual_rate_pct)}`
      : `年度持有成本：${annual.reason ?? DASH}`
  );
  return lines;
}

export function levelLabel(level: "high" | "mid" | "low"): string {
  return level === "high" ? "高" : level === "mid" ? "中" : "低";
}

export interface ScenarioView {
  available: boolean;
  reason: string | null;
  lines: string[];
}

/**
 * 情景分布（#1944 块 Bootstrap）：只把后端口径翻成文字，不在前端二次推导。
 *
 * - 分位顺序固定 p5 → p50 → p95（不按大小重排，三段是同一个分布的三个刻度）；
 * - `available=false` 时只给原因，不给数字（不拿 0 顶替）；
 * - 期限与块长随行展示，用户能对上「这是 60 个交易日、20 日块」的口径。
 */
export function scenarioView(data: FundDiagnosisResult): ScenarioView {
  const block = data.scenario;
  if (!block) {
    return { available: false, reason: "情景分布暂不可用", lines: [] };
  }
  if (!block.available || !block.percentiles_pct) {
    return {
      available: false,
      reason: block.reason ?? "情景分布暂不可用",
      lines: []
    };
  }
  const p = block.percentiles_pct;
  return {
    available: true,
    reason: null,
    lines: [
      `未来 ${block.horizon_days} 个交易日（${block.block_days} 日块重采样）：p5 ${pct(p.p5)} · p50 ${pct(p.p50)} · p95 ${pct(p.p95)}`,
      block.loss_probability_pct == null
        ? "亏损概率 —"
        : `亏损概率 ${block.loss_probability_pct.toFixed(1)}%`
    ]
  };
}
