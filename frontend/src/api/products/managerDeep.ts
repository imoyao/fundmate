// frontend/src/api/products/managerDeep.ts
// 经理深度分析（2026-12-23 S3/S4；#2878 子域拆分，端点契约勿改）
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

// ── 经理深度分析（2026-12-23 S3/S4）──
// 一个端点吐五块派生结果：市值档 / 超额归因 / 风格象限 / 多基金相关 / 回撤锚点。
// 数值口径与阈值均由后端定稿（`services/manager/manager_*.py`），**前端不做任何换算**——
// 回归系数、百分位、置信度都是"已经算好的答案"，前端再算一次必然与后端分叉。

/** 市值档：数据推定 + 用户认定**分开呈现**（`source` 必填语义） */
export interface ManagerCapTierBlock {
  available: boolean;
  /** 数据推定的档位（`null` = 证据不足，未达 60% 门槛） */
  tier: string | null;
  /** 建议档：累计占比过半的那个档，永远有值（除非整块不可用） */
  inferred: string | null;
  /** 建议档的置信度（= 该档累计含权占比 %） */
  confidence: number | null;
  /** 是否达到判档门槛（60%） */
  threshold_met: boolean;
  /** 最终采用的档位（用户认定优先） */
  effective: string | null;
  /** `data` 算的 / `user` 用户指定的 / `unspecified` 都没有 */
  source: "data" | "user" | "unspecified";
  /** 用户认定与数据推定冲突（仅"数据给出了档"时才会为 true） */
  conflict: boolean;
  conflict_note: string | null;
  user_note: string | null;
  override_updated_at: string | null;
  shares?: Record<string, number>;
  micro_purity?: number | null;
  a_share_pct?: number;
  non_a_pct?: number;
  unmatched_pct?: number;
  reason?: string | null;
  basis?: string;
}

/** 三因子回归：截距即 α（风格解释不掉的那部分） */
export interface ManagerAttributionBlock {
  available: boolean;
  /** 年化 α（百分数，10.49 = +10.49%） */
  alpha_annual?: number;
  alpha_t?: number | null;
  /** 同时要求 t 达标且 α 为正（后端判定，前端不重算） */
  significant?: boolean;
  betas?: Record<string, number>;
  t_stats?: Record<string, number>;
  r2?: number | null;
  n?: number;
  sample_short?: boolean;
  dropped_points?: number;
  style_div_drift_annual?: number;
  basis?: string;
  reason?: string;
  /** α 的贝叶斯收缩敏感性区间（#4042）：只做展示，不参与结论判定 */
  shrinkage?: ManagerShrinkage;
}

/**
 * α 收缩区间（#4042）。
 *
 * 先验 N(0, 5%) 与回归估计按精度加权；`intervalIncludesZero` 由**后端判定**
 * （前端不重算），它回答的是「这点 α 有多少可能是运气」。**不参与结论层计数。**
 */
export interface ManagerShrinkage {
  available: boolean;
  prior_mean_annual?: number;
  prior_sd_annual?: number;
  posterior_mean_annual?: number | null;
  low_annual?: number | null;
  high_annual?: number | null;
  se_annual?: number | null;
  interval_includes_zero?: boolean | null;
  reason?: string | null;
  basis?: string;
}

export interface ManagerQuadrantCell {
  key: string;
  label: string;
  months: number;
  /** 月均超额（百分数） */
  mean_excess: number | null;
  /** 胜率（百分数 0~100） */
  win_rate: number | null;
}

export interface ManagerQuadrantBlock {
  available: boolean;
  total_months?: number;
  unclassified_months?: number;
  cells?: ManagerQuadrantCell[];
  basis?: string;
  reason?: string;
}

export interface ManagerCorrelationPair {
  a: string;
  b: string;
  corr: number | null;
  days: number;
  /** 共同交易日 < 250：数值照给，但界面必须标注 */
  sample_short: boolean;
}

/** 同基金不同份额（A/C 等）去重分组：只保留一只代表进入两两相关 */
export interface ManagerShareClassGroup {
  base_name: string;
  kept_code: string;
  kept_share: string;
  excluded_codes: string[];
  company_id: number | null;
}

export interface ManagerCorrelationBlock {
  available: boolean;
  window?: { start: string; end: string };
  codes?: string[];
  /** 与 codes 同序的中文名，缺名降级为代码（矩阵/列表展示用，不再露裸编码） */
  funds?: Array<{ code: string; name: string }>;
  pairs?: ManagerCorrelationPair[];
  insufficient?: string[];
  min_sample_days?: number;
  truncated_funds?: number;
  share_class_groups?: ManagerShareClassGroup[];
  basis?: string;
  reason?: string;
}

export interface ManagerDeepDrawdownAnchor {
  threshold: number;
  first_date: string | null;
  further_drawdown: number;
  return_1y: number | null;
  return_2y: number | null;
  days_to_recover: number | null;
  /** 触及次数——n=1 的外推是叙事不是统计，必须展示 */
  occurrences: number;
}

export interface ManagerDrawdownBlock {
  available: boolean;
  max_drawdown?: number;
  current_drawdown?: number;
  peak_date?: string | null;
  trough_date?: string | null;
  recovery_date?: string | null;
  recover_days?: number | null;
  anchor?: ManagerDeepDrawdownAnchor;
  basis?: string;
  reason?: string;
}

/** 单条判据（结论层规则表的一行） */
export interface ManagerConclusionRule {
  key: string;
  label: string;
  /** false = 该判据的数据还没接入；此时 `passed` 必为 null（不是 false） */
  available: boolean;
  passed: boolean | null;
  /** 判据原文（阈值 + 口径） */
  criterion: string;
  /** 实测值文案，如「t=0.94」 */
  observed: string | null;
  /** 不可用的原因（为什么没数据，不是不满足） */
  reason: string | null;
}

/** 结论层：三档跟踪强度（不含买卖动作词） */
export interface ManagerConclusionBlock {
  tier: "watch" | "observe" | "skip" | null;
  label: string | null;
  /** 一句话结论（档位 + 最紧的约束） */
  summary: string;
  satisfied: number;
  available_count: number;
  total_count: number;
  coverage_note: string;
  rules: ManagerConclusionRule[];
}

/** 季频规模与申赎（P1，天天基金 F10 gmbd；与 `funds.scale` 快照口径不同） */
export interface ManagerScaleBlock {
  available: boolean;
  /** 季报期末净资产（亿元），非 `funds.scale` 的当前估算 */
  net_assets?: number | null;
  net_assets_period?: string | null;
  scale_percentile?: {
    available: boolean;
    percentile: number | null;
    pool_size: number;
    reason: string | null;
  };
  /** 正数=净流出，负数=净流入（分母为窗口期初份额） */
  redeem?: {
    available: boolean;
    ratio: number | null;
    quarters: number;
    subscribe: number | null;
    redeem: number | null;
    opening_shares: number | null;
    reason: string | null;
  };
  basis?: string;
  reason?: string;
}

/** 规模稀释 × 资金流双轴序列的一点（S5） */
export interface ManagerScaleTrendPoint {
  report_date: string;
  /** 季报期末净资产（亿元） */
  net_assets: number | null;
  total_shares: number | null;
  /** 期间申购 − 赎回（亿份），正数=净流入 */
  net_flow_shares: number | null;
  /** 净流入 / 上期末总份额（%），正数=净流入 */
  net_flow_pct: number | null;
  /** 截至该期最近 252 个交易日的三因子年化 α（%），与因子暴露块同源 */
  rolling_alpha_annual: number | null;
}

export interface ManagerScaleTrendBlock {
  available: boolean;
  points: ManagerScaleTrendPoint[];
  alpha_available: boolean;
  reason: string | null;
  basis: string;
}

/** 改判条件面板的一条缺口 / 信号（复用结论层规则表） */
export interface ManagerReviewRuleBrief {
  key: string;
  label: string;
  criterion: string;
  observed: string | null;
  reason: string | null;
  available: boolean;
  passed: boolean | null;
}

export interface ManagerReviewConditionsBlock {
  available: boolean;
  current_tier: "watch" | "observe" | "skip" | null;
  current_label: string | null;
  coverage: string;
  upgrade: {
    target: "watch" | "observe" | null;
    target_label: string | null;
    required_satisfied: number | null;
    current_satisfied: number;
    still_needed: number;
    gaps: ManagerReviewRuleBrief[];
    note: string;
  };
  downgrade: {
    target: "watch" | "observe" | "skip" | null;
    target_label: string | null;
    signals: ManagerReviewRuleBrief[];
    note: string;
  };
  anchor_note: string | null;
  basis: string;
}

/** 对比方案（#4042）：页面必须能说清「这套结论按什么基准算」 */
export interface ManagerLegs {
  key: string;
  label: string;
  market: string;
  /** 比较基准的中文名（如「偏股混合型基金指数」） */
  market_label?: string;
  small: string;
  growth: string;
  value: string;
  style_label: string;
  size_label: string;
  note: string;
  caliber_version: string;
}

export interface ManagerLegOption {
  key: string;
  label: string;
  note: string;
  style: string;
  size: string;
}

/** 一只重仓股的同期对照（#4041）；缺行情时 `available=false` + reason，不插值 */
export interface ManagerHoldingQuote {
  available: boolean;
  start_date?: string;
  end_date?: string;
  points?: number;
  return_pct?: number;
  benchmark_pct?: number;
  excess_pct?: number;
  price_basis?: "adj_close" | "close";
  reason?: string;
}

export interface ManagerHoldingPenetrationItem {
  stock_code: string;
  stock_name: string | null;
  ratio_in_nv: number | null;
  rank: number | null;
  symbol: string | null;
  quote: ManagerHoldingQuote;
}

/** 一期集中度（同口径才可比，跨口径期次进 `skipped_periods`） */
export interface ManagerHoldingConcentration {
  period: string;
  report_date: string;
  basis: string;
  stock_count: number;
  top10_ratio: number | null;
}

/** 持仓穿透对照块（#4041） */
export interface ManagerHoldingsBlock {
  available: boolean;
  fund_code?: string;
  period?: string;
  report_date?: string;
  holding_basis?: string;
  items?: ManagerHoldingPenetrationItem[];
  concentration?: ManagerHoldingConcentration[];
  concentration_note?: string;
  skipped_periods?: { period: string; basis: string; reason: string }[];
  quote_coverage?: { covered: number; total: number };
  basis_note?: string;
  reason?: string | null;
}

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

/** 经理深度分析聚合结果（`GET /api/products/manager-deep-analysis/`） */
export interface ManagerDeepAnalysisResult {
  mgr_code: string;
  name: string;
  company: string | null;
  algo_version: string;
  as_of: string | null;
  window: { start: string; end: string; years: number };
  subject: {
    fund_code: string | null;
    fund_name: string | null;
    /** false = 代表作取不到、退化成了「净值点数最多的基金」，界面要如实说 */
    is_representative: boolean;
  };
  cap_tier: ManagerCapTierBlock;
  attribution: ManagerAttributionBlock;
  quadrants: ManagerQuadrantBlock;
  correlation: ManagerCorrelationBlock;
  drawdown: ManagerDrawdownBlock;
  scale: ManagerScaleBlock;
  scale_trend: ManagerScaleTrendBlock;
  conclusion: ManagerConclusionBlock;
  review_conditions: ManagerReviewConditionsBlock;
  /** 本次使用的对比方案（#4042） */
  legs: ManagerLegs;
  /** 可切换的对比方案预设（顺序即展示顺序） */
  legs_options: ManagerLegOption[];
  /** 持仓穿透对照（#4041） */
  holdings: ManagerHoldingsBlock;
  /** P4 六维度证据块（#4177；旧缓存可能缺失，渲染时按 unavailable 处理） */
  holdings_detail?: EvidenceHoldingsDetail;
  scale_capacity?: EvidenceScaleCapacity;
  holder_structure?: EvidenceHolderStructure;
  profit_fees?: EvidenceProfitFees;
  peer_quantiles?: EvidencePeerQuantiles;
  evidence_anchors?: EvidenceAnchors;
  /** 报告里提到的基金代码 → 名称（展示「名称 + 编码」与内部链接用；旧缓存可能缺失） */
  fund_names?: Record<string, string>;
  factor_codes: Record<string, string>;
  /** 命中输入指纹缓存（同一份数据不重复算） */
  cached: boolean;
  computed_at?: string | null;
}

/**
 * 经理深度分析。**付费功能**：未开通家庭返回 403 + `error_code=1007`，
 * 用 `classifyProPanelFailure` 区分「该升级」与「真故障」。
 */
export function getManagerDeepAnalysis(params: {
  mgr_code: string;
  refresh?: boolean;
  /** 对比方案预设（#4042）：切换方案会走不同指纹，不会串用上一次的缓存 */
  legs?: string;
}) {
  return http.request<ApiResponse<ManagerDeepAnalysisResult>>(
    "get",
    "/api/products/manager-deep-analysis/",
    { params }
  );
}

// ── P2 说与做一致性（#4037，独立端点）──
// 为什么单独一个端点而不是并进上面的聚合：这一块的原料只在上游（季报对账明细），
// 并进聚合就等于让「打开经理页」变成一次外部请求。独立取、独立降级。

/** 一条行业对账：上游摘要 + 从季报原文摘出的**可定位**引句 + 三档枚举标签 */
export interface ManagerSayDoNode {
  industry: string | null;
  node_type: string | null;
  /** 上游原值（`一致` / `不一致` / `隐形看好` / `隐形看空`），保留供复核 */
  upstream_status: string | null;
  /** 上游动作标签（`知行合一增持` / `反向清仓` / `悄悄建仓` …） */
  action_tag: string | null;
  /** 本层三档枚举：由上游字段映射，**不经模型** */
  label: "一致" | "有温差" | "信息不足";
  /** 上游对「小作文」的改写摘要（不是原文，故单独命名字段） */
  statement: string | null;
  /** 上游摘要是否本身就出现在原文里（false = 改写过的） */
  statement_verbatim: boolean;
  /** 从季报原文摘出的原句（可用 `quote_offset` 在原文中定位） */
  quote: string | null;
  /** 命中的行业名或公共短语，给人复核用 */
  quote_matched: string | null;
  quote_offset: number | null;
  quote_reason: string | null;
  industries: {
    name: string | null;
    tier: string | null;
    ratio_in_nv: number | null;
    change_label: string | null;
    ratio_change: number | null;
  }[];
}

export interface ManagerSayDoBlock {
  available: boolean;
  label: "一致" | "有温差" | "信息不足";
  summary: string | null;
  /** 不可用 / 降级原因（`available=false` 与 `stale=true` 时都有） */
  reason?: string | null;
  fund_code?: string | null;
  fund_name?: string | null;
  report_date?: string | null;
  report_type?: string | null;
  counts?: {
    total: number;
    consistent: number;
    drift: number;
    unknown: number;
    quote_verbatim: number;
  };
  upstream_counts?: Record<string, number | null>;
  nodes?: ManagerSayDoNode[];
  /** 探测过的基金及结果（诚实交代「为什么是这只基金」） */
  probed_funds?: { fund_code: string; status: string; reason: string | null }[];
  algo_version?: string;
  /** 强制出处标注（页尾原样展示，不得改写或省略） */
  source_note?: string;
  basis?: string;
  cached?: boolean;
  /** true = 展示的是过期快照（上游刷新失败） */
  stale?: boolean;
  fetched_at?: string | null;
}

/**
 * 经理「说与做一致性」（P2）。**付费功能**，与深度分析同档门禁。
 *
 * 该端点在缓存过期时会触达上游，故有 TTL + 负缓存 + 一键关停；失败一律
 * `200 + available=false`，前端按块降级即可，不会因为它在页面上把整卡打掉。
 */
export function getManagerSayDo(params: {
  mgr_code: string;
  refresh?: boolean;
}) {
  return http.request<ApiResponse<ManagerSayDoBlock>>(
    "get",
    "/api/products/manager-say-do/",
    { params }
  );
}
