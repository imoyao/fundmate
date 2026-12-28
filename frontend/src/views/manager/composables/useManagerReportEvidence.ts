import type {
  EvidenceCoverage,
  EvidenceHoldingsDetail,
  EvidencePeerQuantiles
} from "@/api/products/managerDeep";

export function fmt(value: unknown, digits = 2, signed = false): string {
  if (value === null || value === undefined || typeof value === "boolean")
    return "—";
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  return `${signed && num > 0 ? "+" : ""}${num.toFixed(digits)}`;
}
export function pct(value: unknown, digits = 2, signed = false): string {
  const text = fmt(value, digits, signed);
  return text === "—" ? "—" : `${text}%`;
}
export function tone(value: unknown): string {
  const num = Number(value);
  if (!Number.isFinite(num) || num === 0) return "";
  return num > 0 ? "is-up" : "is-down";
}
export function covLabel(block?: { coverage?: EvidenceCoverage }): string {
  return block?.coverage === "available"
    ? "可核对"
    : block?.coverage === "partial"
      ? "部分可核对"
      : "无数据";
}
export function covClass(block?: { coverage?: EvidenceCoverage }): string {
  return block?.coverage === "available"
    ? "is-avail"
    : block?.coverage === "partial"
      ? "is-part"
      : "is-none";
}
export function missingReason(block?: { reason?: string | null }): string {
  return (
    block?.reason || "本地无对应数据源，缺失字段保持为空，不以 0 或估算值回填。"
  );
}

export function overlapText(holdings?: EvidenceHoldingsDetail): string {
  const o = holdings?.overlap;
  if (!o?.available) return `重合度：${o?.reason || "仅一期披露"}`;
  const denom = Math.max(o.latest_count || 0, o.prev_count || 0);
  return `${o.prev_period || "—"} → ${o.latest_period || "—"} 前十大重合 ${o.overlap_count ?? "—"} / ${denom}（${fmt(o.overlap_ratio, 1)}%）`;
}

export function deviationText(holdings?: EvidenceHoldingsDetail): string {
  const d = holdings?.benchmark_deviation;
  if (!d?.available) return `基准偏离：${d?.reason || "无行情覆盖"}`;
  return `重仓同期加权超额 ${pct(d.weighted_excess_pct, 2, true)}（覆盖 ${d.covered ?? "—"} / ${d.total ?? "—"} 只）`;
}

export function peerRows(peer?: EvidencePeerQuantiles) {
  const labels: Array<[string, string, boolean]> = [
    ["annual_return", "年化收益", false],
    ["max_drawdown", "最大回撤", false],
    ["annual_volatility", "年化波动率", false],
    ["size", "基金规模（亿元）", true]
  ];
  const metrics = peer?.metrics || {};
  return labels.map(([key, label, isSize]) => {
    const stat = metrics[key];
    return {
      label,
      value: isSize ? fmt(stat?.value, 4) : pct(stat?.value),
      percentile: stat?.available ? `${fmt(stat.percentile)}%` : "—",
      poolSize: stat?.pool_size ?? "—",
      reason: stat?.reason || "—"
    };
  });
}
