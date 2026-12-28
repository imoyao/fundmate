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

export interface EvidenceHolderStructure {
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

export interface EvidenceProfitFees {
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
