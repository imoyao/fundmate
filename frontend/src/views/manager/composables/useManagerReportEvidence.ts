import type {
  EvidenceCoverage,
  EvidenceHolderStructure,
  EvidenceHoldingsDetail,
  EvidencePeerQuantiles,
  EvidenceProfitFees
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
/**
 * 事实层文案里可能残留表名、字段名、内部枚举或工程诊断串（含旧缓存）。
 * 展示层统一拦下并回落人话，避免代码细节漏到前端页面。
 */
const INTERNAL_TEXT_RE =
  /(P\d(?:-\d)?\s*事实层|fund_[a-z_]+|basis\s*=|acc_nav|no_stint_record|manager_say_do_cache|cyrjg|无源|无风险快照|三项未齐全|[a-z_]+\.[a-z_]+)/i;

export function displayReason(
  raw?: string | null,
  fallback = "本地暂无可核对的对应数据，缺失项不填 0、不估算。"
): string {
  const text = (raw || "").trim();
  return text && !INTERNAL_TEXT_RE.test(text) ? text : fallback;
}

export function sourceText(
  raw?: string | null,
  fallback = "本地定期报告与净值库"
): string {
  const text = (raw || "").trim();
  return text && !INTERNAL_TEXT_RE.test(text) ? text : fallback;
}

export function missingReason(block?: { reason?: string | null }): string {
  return displayReason(block?.reason);
}

export function overlapText(holdings?: EvidenceHoldingsDetail): string {
  const o = holdings?.overlap;
  if (!o?.available) return `重合度：${displayReason(o?.reason, "仅一期披露")}`;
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

/** P5-2 #4181 → P6-1 #4194：持有人结构行（含定期报告正文扩展字段，无源返回空）。 */
export function holderRows(holder?: EvidenceHolderStructure) {
  if (!holder?.available) return [];
  return [
    { label: "机构持有比例", value: pct(holder.institution_ratio) },
    { label: "个人持有比例", value: pct(holder.retail_ratio) },
    { label: "基金经理自持", value: pct(holder.manager_holding_ratio) },
    {
      label: "基金经理自持区间",
      value: holder.manager_holding?.range_text || "—"
    },
    {
      label: "高管 / 投研负责人持有区间",
      value: holder.executive_holding?.range_text || "—"
    },
    { label: "内部员工持有比例", value: pct(holder.employee_holding_ratio) },
    { label: "内部员工持有份额", value: fmt(holder.employee_shares) },
    { label: "持有人户数", value: fmt(holder.holder_accounts, 0) },
    { label: "户均份额", value: fmt(holder.avg_shares_per_account) },
    {
      label: "过去一年盈利投资者占比",
      value: pct(holder.profitable_investor_ratio)
    }
  ];
}

/** P5-2 #4181：利润表、本期实际计提与年化费率快照分口径列示，不混用。 */
export function profitRows(profit?: EvidenceProfitFees) {
  if (!profit?.actual_fees) return [];
  const actual = profit.actual_fees;
  const fees = profit.fees;
  const amount = (value: unknown) =>
    value === null || value === undefined || !Number.isFinite(Number(value))
      ? "—"
      : `¥${Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return [
    {
      label: "本期利润（净利润）",
      group: "利润表（元）",
      value: amount(profit.period_profit)
    },
    {
      label: "已实现收益（投资收益）",
      group: "利润表（元）",
      value: amount(profit.realized_profit)
    },
    {
      label: "公允价值变动收益",
      group: "利润表（元）",
      value: amount(profit.fair_value_change)
    },
    {
      label: "交易费用率",
      group: "利润表（%）",
      value: pct(profit.trading_fee_ratio, 4)
    },
    {
      label: "管理人报酬",
      group: "本期实际计提（元）",
      value: amount(actual?.management_fee)
    },
    {
      label: "托管费",
      group: "本期实际计提（元）",
      value: amount(actual?.custody_fee)
    },
    {
      label: "销售服务费",
      group: "本期实际计提（元）",
      value: amount(actual?.sales_service_fee)
    },
    {
      label: "交易费用",
      group: "本期实际计提（元）",
      value: amount(actual?.trading_fee)
    },
    {
      label: "管理费 / 托管费 / 销售服务费",
      group: "年化费率快照（%）",
      value: fees?.available
        ? `${pct(fees.management_fee_pct, 4)} / ${pct(fees.custody_fee_pct, 4)} / ${pct(fees.sales_service_fee_pct, 4)}`
        : "—"
    }
  ];
}

/** 仅费率快照可用时的降级表行（无定期报告利润表）。 */
export function feeSnapshotRows(profit?: EvidenceProfitFees) {
  const fees = profit?.fees;
  if (!fees?.available) return [];
  return [
    { label: "管理费", value: pct(fees.management_fee_pct, 4) },
    { label: "托管费", value: pct(fees.custody_fee_pct, 4) },
    { label: "销售服务费", value: pct(fees.sales_service_fee_pct, 4) },
    { label: "合计年化费率", value: pct(fees.total_operating_fee_pct, 4) }
  ];
}
