// P4 证据核对页的六维度事实类型（#4177），由 managerDeep.ts 汇总转发。

/** P4 证据覆盖度：available / partial / unavailable（#4177） */
export type EvidenceCoverage = "available" | "partial" | "unavailable";

export interface EvidenceHoldingsDetail {
  coverage?: EvidenceCoverage;
  available?: boolean;
  basis_note?: string | null;
  reason?: string | null;
  holdings?: {
    period?: string | null;
    report_date?: string | null;
    stock_count?: number | null;
    top10_ratio?: number | null;
    top_holdings?: Array<{
      rank?: number | null;
      stock_code?: string | null;
      stock_name?: string | null;
      ratio_in_nv?: number | null;
    }>;
  } | null;
  industry?: {
    available?: boolean;
    report_period?: string | null;
    scheme?: string | null;
    scheme_label?: string | null;
    cr3?: number | null;
    cr5?: number | null;
    hhi?: number | null;
    items?: Array<{
      industry_name?: string | null;
      ratio_in_nv?: number | null;
    }>;
    reason?: string | null;
  } | null;
  overlap?: {
    available?: boolean;
    prev_period?: string | null;
    latest_period?: string | null;
    overlap_count?: number | null;
    latest_count?: number | null;
    prev_count?: number | null;
    overlap_ratio?: number | null;
    reason?: string | null;
  } | null;
  benchmark_deviation?: {
    available?: boolean;
    weighted_excess_pct?: number | null;
    covered?: number;
    total?: number;
    reason?: string | null;
  } | null;
}

export interface EvidenceScaleCapacity {
  coverage?: EvidenceCoverage;
  available?: boolean;
  basis_note?: string | null;
  reason?: string | null;
  latest_period?: string | null;
  latest_net_assets_yi?: number | null;
  growth?: { qoq_pct?: number | null; yoy_pct?: number | null };
  series?: Array<{
    report_date?: string | null;
    net_assets_yi?: number | null;
    total_shares_yi?: number | null;
    qoq_growth_pct?: number | null;
  }>;
  capacity_signals?: Array<{
    key?: string;
    label?: string | null;
    observed?: number | null;
    threshold?: number | null;
    triggered?: boolean | null;
    reason?: string | null;
  }>;
}

export interface EvidenceHolderStructure extends EvidenceHolderExtras {
  coverage?: EvidenceCoverage;
  available?: boolean;
  period?: string | null;
  institution_ratio?: number | null;
  retail_ratio?: number | null;
  manager_holding_ratio?: number | null;
  employee_holding_ratio?: number | null;
  reason?: string | null;
  basis?: string | null;
}

export interface EvidenceProfitFees extends EvidenceProfitExtras {
  coverage?: EvidenceCoverage;
  available?: boolean;
  period?: string | null;
  period_profit?: number | null;
  realized_profit?: number | null;
  fair_value_change?: number | null;
  trading_fee_ratio?: number | null;
  statement_reason?: string | null;
  reason?: string | null;
  basis?: string | null;
  fees?: {
    available?: boolean;
    complete?: boolean;
    management_fee_pct?: number | null;
    custody_fee_pct?: number | null;
    sales_service_fee_pct?: number | null;
    total_operating_fee_pct?: number | null;
    reason?: string | null;
  } | null;
  /** 本期实际计提（元），与年化费率快照 fees 分列 */
  actual_fees?: {
    period?: string | null;
    unit?: string | null;
    management_fee?: number | null;
    custody_fee?: number | null;
    sales_service_fee?: number | null;
    trading_fee?: number | null;
  } | null;
}

export interface EvidencePeerQuantiles {
  coverage?: EvidenceCoverage;
  available?: boolean;
  peer_definition?: {
    fund_type_name?: string | null;
    basis?: string | null;
  } | null;
  metrics?: Record<
    string,
    {
      available?: boolean;
      value?: number | null;
      percentile?: number | null;
      pool_size?: number;
      reason?: string | null;
    }
  > | null;
  basis?: string | null;
  reason?: string | null;
}

export interface EvidenceAnchors {
  coverage?: EvidenceCoverage;
  available?: boolean;
  basis_note?: string | null;
  reason?: string | null;
  source?: {
    report_date?: string | null;
    report_type?: string | null;
    fund_name?: string | null;
    fund_code?: string | null;
    data_source?: string | null;
    title_note?: string | null;
  } | null;
  anchors?: Array<{
    industry?: string | null;
    node_type?: string | null;
    quote?: string | null;
    quote_matched?: boolean | null;
  }>;
}

/** P6-1 #4194：定期报告正文扩展指标（持有人结构） */
export interface EvidenceHolderExtras {
  holder_accounts?: number | null;
  avg_shares_per_account?: number | null;
  employee_shares?: number | null;
  profitable_investor_ratio?: number | null;
  manager_holding?: {
    period?: string | null;
    range_text?: string | null;
    unit?: string | null;
    lower_wan?: number | null;
    upper_wan?: number | null;
    manager_name?: string | null;
    reason?: string | null;
  } | null;
  manager_holding_reason?: string | null;
  executive_holding?: {
    period?: string | null;
    range_text?: string | null;
    unit?: string | null;
  } | null;
  periodic_source?: {
    art_code?: string | null;
    report_title?: string | null;
    parse_version?: string | null;
  } | null;
}

/** P6-1 #4194：本期加权平均净值利润率与份额净值增长率分列、规模三分解、交易纪律 */
export interface EvidenceProfitExtras {
  weighted_avg_nav_profit_rate?: number | null;
  nav_growth_rate?: number | null;
  return_caliber_note?: string | null;
  scale_decomposition?: {
    period?: string | null;
    begin_net_assets_yi?: number | null;
    end_net_assets_yi?: number | null;
    period_profit_yuan?: number | null;
    net_subscription_implied_yi?: number | null;
    begin_shares?: number | null;
    subscribe_shares?: number | null;
    redeem_shares?: number | null;
    end_shares?: number | null;
    net_share_change?: number | null;
    reason?: string | null;
  } | null;
  trading_discipline?: {
    period?: string | null;
    stock_buy_cost?: number | null;
    stock_sell_income?: number | null;
    annualized_side_turnover_pct?: number | null;
    weighted_pb?: number | null;
    sell_realized_pnl_rate?: number | null;
    unavailable_reason?: string | null;
    field_reasons?: {
      weighted_pb?: string | null;
      sell_realized_pnl_rate?: string | null;
    } | null;
  } | null;
  /** #4215：年化总成本率（本期费用合计 ÷ 同报告期末净资产 × 年化系数） */
  annualized_total_cost_pct?: number | null;
  annualized_total_cost?: {
    period?: string | null;
    total_expense_yuan?: number | null;
    net_assets_yi?: number | null;
    annualization_factor?: number | null;
    annualized_total_cost_pct?: number | null;
    basis?: string | null;
    reason?: string | null;
  } | null;
}

/** P6-2 #4195：多产品横向矩阵 */
export interface EvidenceProductMatrix {
  coverage?: EvidenceCoverage;
  available?: boolean;
  basis?: string | null;
  unavailable_reason?: string | null;
  reason?: string | null;
  rows?: Array<{
    fund_code?: string | null;
    fund_name?: string | null;
    start_date?: string | null;
    is_current?: boolean;
    is_co_managed?: boolean;
    tenure_annual_return?: number | null;
    max_drawdown?: number | null;
    net_assets_yi?: number | null;
    equity_position_ratio?: number | null;
    institution_ratio?: number | null;
    manager_holding_range?: string | null;
    total_operating_fee_pct?: number | null;
    peer_return_percentile?: number | null;
    reason?: string | null;
  }>;
}

/** P6-2 #4195：基金层面收益口径卡片（与账户 XIRR 独立） */
export interface EvidenceFundReturnCaliber {
  coverage?: EvidenceCoverage;
  available?: boolean;
  scope?: "fund_holders";
  period?: string | null;
  weighted_avg_nav_profit_rate?: number | null;
  nav_growth_rate?: number | null;
  holder_return_gap_pp?: number | null;
  holder_return_gap_interpretation?: string | null;
  profitable_investor_ratio?: number | null;
  scale_decomposition?: EvidenceProfitExtras["scale_decomposition"];
  basis?: string | null;
  reason?: string | null;
}

/** P6-2 #4195：言行一致性判定表 */
export interface EvidenceSayDoVerdicts {
  coverage?: EvidenceCoverage;
  available?: boolean;
  basis?: string | null;
  reason?: string | null;
  rows?: Array<{
    verdict?: string | null;
    reason?: string | null;
    industry?: string | null;
    node_type?: string | null;
    quote?: string | null;
    quote_matched?: string | null;
    quote_offset?: number | null;
    statement?: string | null;
    upstream_label?: string | null;
    industries?: Array<{
      name?: string | null;
      ratio_in_nv?: number | null;
      change_label?: string | null;
      ratio_change?: number | null;
    }>;
  }>;
}

/** P6-2 #4195：持仓分层与交易纪律 */
export interface EvidenceHoldingLayers {
  coverage?: EvidenceCoverage;
  available?: boolean;
  basis?: string | null;
  period?: string | null;
  effective_count?: number | null;
  fragment_count?: number | null;
  fragments?: Array<{
    stock_code?: string | null;
    stock_name?: string | null;
    ratio_in_nv?: number | null;
  }>;
  weighted_pb?: number | null;
  sell_realized_pnl_rate?: number | null;
  annualized_side_turnover_pct?: number | null;
  /** #4215：年化总成本率（本期费用合计 ÷ 同报告期末净资产 × 年化系数） */
  annualized_total_cost_pct?: number | null;
  annualized_total_cost_reason?: string | null;
  valuation_monotonicity?: string | null;
  reason?: string | null;
  unavailable_reason?: string | null;
  field_reasons?: {
    weighted_pb?: string | null;
    sell_realized_pnl_rate?: string | null;
  } | null;
}

/** 超额形态诊断：月度超额集中度、波动、超额回撤与上下行捕获（纯本地日收益派生） */
export interface ManagerExcessShape {
  coverage?: EvidenceCoverage;
  available?: boolean;
  sample_months?: number;
  top_months?: number;
  top5_share_pct?: number | null;
  monthly_excess_std_pct?: number | null;
  excess_max_drawdown_pct?: number | null;
  up_capture_pct?: number | null;
  down_capture_pct?: number | null;
  positive_months?: number;
  negative_months?: number;
  monthly?: Array<{
    month: string;
    fund_pct: number;
    bench_pct: number;
    excess_pct: number;
  }>;
  basis?: string;
  reason?: string | null;
}

/** 经理深度分析事实包中的证据块集合（P4 #4177 → P6-2 #4195；旧缓存可能缺失，渲染时按 unavailable 处理） */
export interface ManagerEvidenceBundle {
  excess_shape?: ManagerExcessShape;
  holdings_detail?: EvidenceHoldingsDetail;
  scale_capacity?: EvidenceScaleCapacity;
  holder_structure?: EvidenceHolderStructure;
  profit_fees?: EvidenceProfitFees;
  peer_quantiles?: EvidencePeerQuantiles;
  evidence_anchors?: EvidenceAnchors;
  product_matrix?: EvidenceProductMatrix;
  fund_return_caliber?: EvidenceFundReturnCaliber;
  say_do_verdicts?: EvidenceSayDoVerdicts;
  holding_layers?: EvidenceHoldingLayers;
}
