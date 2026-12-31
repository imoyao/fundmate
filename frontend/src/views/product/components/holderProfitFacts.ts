// frontend/src/views/product/components/holderProfitFacts.ts
// P6-3 基金详情页「持有人与利润」展示行（#4196）：只排版后端事实，不造口径。
import {
  fmt,
  pct,
  tone
} from "@/views/manager/composables/useManagerReportEvidence";
import type { FundHolderProfitResult } from "@/api/products/fundEvidence";

export interface FactRow {
  label: string;
  value: string;
  tone?: string;
  hint?: string;
}

/** 持有人结构核心行：与后端 build_holder_structure 同源，经理自持仅万份区间 */
export function holderFactRows(data: FundHolderProfitResult | null): FactRow[] {
  const h = data?.holder_structure;
  if (!h?.available) return [];
  return [
    { label: "机构持有比例", value: pct(h.institution_ratio) },
    { label: "个人持有比例", value: pct(h.retail_ratio) },
    {
      label: "基金经理自持区间",
      value: h.manager_holding?.range_text || "—",
      hint: h.manager_holding?.unit || undefined
    },
    { label: "内部员工持有比例", value: pct(h.employee_holding_ratio) },
    { label: "持有人户数", value: fmt(h.holder_accounts, 0) },
    { label: "户均持有份额", value: fmt(h.avg_shares_per_account) },
    { label: "过去一年盈利投资者占比", value: pct(h.profitable_investor_ratio) }
  ];
}

/** 基金层面收益口径：资金加权近似与时间加权分列，不冒充账户 XIRR */
export function returnCaliberRows(
  data: FundHolderProfitResult | null
): FactRow[] {
  if (!data) return [];
  const weighted = data.weighted_avg_nav_profit_rate;
  const nav = data.nav_growth_rate;
  return [
    {
      label: "本期加权平均净值利润率（资金加权近似）",
      value: pct(weighted, 2, true),
      tone: tone(weighted)
    },
    {
      label: "本期份额净值增长率（时间加权）",
      value: pct(nav, 2, true),
      tone: tone(nav)
    },
    {
      label: "资金加权差（百分点）",
      value: pct(data.weighted_minus_time_pp, 2, true),
      tone: tone(data.weighted_minus_time_pp),
      hint: data.weighted_gap_reason || undefined
    }
  ];
}

/** 规模三分解：期初净资产 → 本期利润 → 净申赎倒轧 → 期末净资产 */
export function scaleFactRows(data: FundHolderProfitResult | null): FactRow[] {
  const s = data?.profit_fees?.scale_decomposition;
  if (!s) return [];
  return [
    { label: "期初净资产（亿元）", value: fmt(s.begin_net_assets_yi, 4) },
    { label: "本期利润（元）", value: fmt(s.period_profit_yuan, 0) },
    {
      label: "净申赎倒轧（亿元）",
      value: fmt(s.net_subscription_implied_yi, 4),
      hint: s.reason || undefined
    },
    { label: "期末净资产（亿元）", value: fmt(s.end_net_assets_yi, 4) },
    {
      label: "期间总申购 / 赎回份额",
      value: `${fmt(s.subscribe_shares, 0)} / ${fmt(s.redeem_shares, 0)}`
    }
  ];
}

/** 费用与换手：年化费率快照 ≠ 本期实际计提；年化单边换手分母缺失显式留空 */
export function feeTurnoverRows(
  data: FundHolderProfitResult | null
): FactRow[] {
  const profit = data?.profit_fees;
  if (!profit) return [];
  const fees = profit.fees;
  const turnover = profit.trading_discipline;
  const yuan = (value: unknown) =>
    value === null || value === undefined || !Number.isFinite(Number(value))
      ? "—"
      : `¥${Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return [
    { label: "管理费（年化）", value: pct(fees?.management_fee_pct) },
    { label: "托管费（年化）", value: pct(fees?.custody_fee_pct) },
    { label: "销售服务费（年化）", value: pct(fees?.sales_service_fee_pct) },
    {
      label: "合计运作费率（年化）",
      value: pct(fees?.total_operating_fee_pct)
    },
    {
      label: "本期交易费用（元）",
      value: yuan(profit.actual_fees?.trading_fee)
    },
    {
      label: "年化单边换手",
      value: pct(turnover?.annualized_side_turnover_pct),
      hint: turnover?.reason || undefined
    }
  ];
}

/** 机构占比趋势：按报告期旧→新排列，供水平条展示 */
export function institutionTrendRows(data: FundHolderProfitResult | null) {
  return [...(data?.institution_trend ?? [])].reverse().map(row => ({
    ...row,
    width:
      row.institution_ratio !== null && Number.isFinite(row.institution_ratio)
        ? `${Math.max(0, Math.min(100, row.institution_ratio))}%`
        : "0%"
  }));
}

/**
 * 首屏 KPI 卡（2026-12-31 用户反馈「这么多文字谁去读」）：把最值得先看的
 * 六个数字从长标签行里提出来做成指标卡；原行函数保持不变（有单测钉住），
 * 组件层按 label 剔除与 KPI 重复的行。
 */
export interface KpiCard {
  label: string;
  value: string;
  tone?: string;
  hint?: string;
}

export function holderKpiCards(data: FundHolderProfitResult | null): KpiCard[] {
  if (!data) return [];
  const profit = data.profit_fees;
  const scale = profit?.scale_decomposition;
  const cards: KpiCard[] = [
    {
      label: "资金加权收益",
      value: pct(data.weighted_avg_nav_profit_rate, 2, true),
      tone: tone(data.weighted_avg_nav_profit_rate)
    },
    {
      label: "时间加权收益",
      value: pct(data.nav_growth_rate, 2, true),
      tone: tone(data.nav_growth_rate)
    },
    {
      label: "资金加权 − 时间加权",
      value: pct(data.weighted_minus_time_pp, 2, true),
      hint: data.weighted_gap_reason || undefined
    }
  ];
  if (scale) {
    cards.push({
      label: "净申赎倒轧（亿元）",
      value: fmt(scale.net_subscription_implied_yi, 2),
      hint: scale.reason || undefined
    });
  }
  const turnover = profit?.trading_discipline;
  if (turnover) {
    cards.push({
      label: "年化单边换手",
      value: pct(turnover.annualized_side_turnover_pct),
      hint: turnover.reason || undefined
    });
  }
  if (profit?.fees) {
    cards.push({
      label: "合计运作费率（年化）",
      value: pct(profit.fees.total_operating_fee_pct)
    });
  }
  return cards;
}
