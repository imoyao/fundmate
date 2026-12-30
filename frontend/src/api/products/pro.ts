// frontend/src/api/products/pro.ts
// Pro 模块状态 / 深度洞察 / 风险 / 资产配置相关性（#2878 子域拆分；实现逐字搬自 api/products.ts，端点契约勿改）
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/** Pro 单模块可用性位（#2272 · #994 Phase 1 骨架；available 在 Phase 2-4 逐个翻转） */
export interface ProModuleStatus {
  /** 模块是否已上线（performance 已随 Phase 2 翻真） */
  available: boolean;
  /** 落地 Phase（2/2/3/4，见 #994 五阶段排期） */
  phase: number;
}

/**
 * `GET /api/products/pro/` 返回（#2272 骨架；#2324 起由家庭权益驱动）。
 *
 * `paywall_required` **不再是恒量**：后端按家庭权益位现算
 * （`backend/app/services/product/product_pro_status.py` 的 `build_pro_status`），
 * 前端仅在 `VITE_PRO_PAYWALL_ENABLED` 未配置时采信它（三态判定见
 * `views/product/components/proEntitlement.ts` 的 `resolvePaywallEnabled`）。
 */
export interface ProStatusResult {
  symbol: string;
  asset_type: string | null;
  /** Pro 总开关；当前恒 true（模块级可用性由 `modules[*].available` 决定） */
  pro_enabled: boolean;
  /**
   * 是否必须挂付费墙遮罩：家庭一份 Pro 权益都没开通 ⇒ true。
   *
   * 与「模块可用性」是两件事：`available` 说的是**这个模块建好没有**，
   * 本字段说的是**这户人家能不能看**。付费墙开着时内容端点会回 403，
   * 故前端不应把它当展示位来读。
   */
  paywall_required: boolean;
  modules: Record<
    "performance" | "risk" | "allocation" | "diagnosis" | "report",
    ProModuleStatus
  >;
}

/** 拉取单标的 Pro 状态位（详情页「高级洞察 Pro」区块挂载即取，失败由组件降级为无徽标） */
export function fetchProStatus(symbol: string, assetType?: string | null) {
  return http.request<ApiResponse<ProStatusResult>>(
    "get",
    "/api/products/pro/",
    {
      params: { symbol, asset_type: assetType ?? undefined }
    }
  );
}

/** 账户级 XIRR（#1972 口径：跨账户现金流合并 + 当前市值虚拟卖出；空结构全 0） */
export interface ProInsightXirr {
  xirr: number;
  total_invested: number;
  current_value: number;
  total_withdrawn: number;
  total_return: number;
  cashflow_count: number;
}

/** 账户级行为画像（#994 Phase 0 FIFO 口径 v3：盈亏由配对自算并扣买卖双边手续费，不读 realized_pnl） */
export interface ProInsightBehavior {
  /** 全额配对的卖出笔数（胜率/盈亏比样本量） */
  closed_count: number;
  win_rate: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  profit_loss_ratio: number | null;
  /** 平均持有天数（按配对份额加权） */
  avg_holding_days: number | null;
  /** 持仓周期（首笔买入→末笔卖出/今天的自然日跨度，对齐支付宝「持有天数」） */
  holding_period_days: number | null;
  /** Σ 配对盈亏（元），仅全额配对的卖出笔 */
  realized_pnl_total: number | null;
  cash_dividend_total: number | null;
  buy_count: number;
  sell_count: number;
  unmatched_sell_count: number;
  unmatched_sell_shares: number;
  caveats: string[];
}

/** `GET /api/products/pro-insight/` 返回（#994 Phase 2 · 模块一账户级指标）。
 * has_account_data=false 时前端渲染引导文案，不编数字 */
export interface ProInsightResult {
  symbol: string;
  asset_type: string | null;
  has_account_data: boolean;
  xirr: ProInsightXirr;
  behavior: ProInsightBehavior;
}

/** 拉取 Pro 模块一账户级指标（XIRR + 行为画像；登录态注入 family_id） */
export function fetchProInsight(symbol: string, assetType?: string | null) {
  return http.request<ApiResponse<ProInsightResult>>(
    "get",
    "/api/products/pro-insight/",
    {
      params: { symbol, asset_type: assetType ?? undefined }
    }
  );
}

/** Pro 模块二 BIAS 块（既有 bias 引擎口径：刘晨明 LOGBIAS，EMA20 对数乖离） */
export interface ProRiskBias {
  available: boolean;
  /** 乖离率值（%）；正 = 高于均线 */
  bias: number | null;
  /** 引擎信号标签（温度计同款话术） */
  label: string | null;
  /** 波段位置 0-100 */
  position: number | null;
  /** 最新收盘价/净值 */
  close: number | null;
  /** 数据日期（ISO） */
  data_date: string | null;
  /** 行情源失败回退旧缓存时为 true */
  stale: boolean;
  reason: string | null;
}

/** Pro 模块二 风险块（波动率 + VaR 95%，analytics/var.py 口径） */
export interface ProRiskMetrics {
  available: boolean;
  /** 年化波动率（%） */
  annual_volatility: number | null;
  /** VaR 95%（%，负数 = 单日最大可能亏损） */
  var_95: number | null;
  /** 窗口内日收益样本数 */
  sample_returns: number;
  window: string;
  as_of: string | null;
  /** 序列口径（累计净值/前复权…） */
  basis: string | null;
  reason: string | null;
  caveats: string[];
}

/** Pro 模块二 账户级块（持仓市值 × VaR%，模块一 XIRR 同源市值） */
export interface ProRiskAccount {
  has_position: boolean;
  /** 持仓市值（元） */
  position_value: number;
  /** 95% 置信单日最坏亏损（元，负数）；无持仓或 VaR 缺失为 null */
  var_95_yuan: number | null;
}

/** `GET /api/products/pro-risk/` 返回（#994 Phase 2 · 模块二偏离与风险控制）。
 * 块级自治：基金级指标不依赖账户数据，逐块 available + reason */
export interface ProRiskResult {
  symbol: string;
  asset_type: string | null;
  bias: ProRiskBias;
  risk: ProRiskMetrics;
  account: ProRiskAccount;
}

/** Pro 模块三 单只对比对象（当前标的 vs 家庭其余持仓之一） */
export interface ProAllocationPeer {
  symbol: string;
  /** 产品名称（可能为 null：导入时没拿到名字的那几行） */
  name: string | null;
  asset_type: string | null;
  /** 是否 QDII / 海外市场产品（与服务端 `qdii_classifier` 同源）。
   *  不同市场的序列相关性天然偏低，故在标的名前打 Tag 说明，界面不再列「同期交易日」。 */
  is_qdii?: boolean;
  /** Pearson 相关系数（-1 ~ +1）；这里恒有值——算不出的已被后端跳过 */
  correlation: number;
  /** 配对上的同期交易日数（低于 60 天的不出现在结果里） */
  overlap_days: number;
  /** 是否来自活跃持仓（「持有」标识） */
  is_holding: boolean;
  /** 是否在自选清单里（「自选」标识；与持仓可同时为真） */
  is_watchlisted: boolean;
}

/** `GET /api/products/pro-allocation/` 返回（#994 Phase 2 · 模块三资产配置与相关性）。
 * 回答一句话：你以为分散了吗？ */
export interface ProAllocationResult {
  symbol: string;
  asset_type: string | null;
  /** 序列窗口（1Y） */
  window: string;
  /** 配对样本下限（60），前端脚注解释「为什么有持仓没出现在列表里」 */
  min_overlap: number;
  available: boolean;
  /** 不可用时原因（无序列 / 无其他持仓或自选 / 全部 peer 都算不出） */
  reason: string | null;
  /** 基准标的序列有效点数 */
  sample_days: number;
  /** 序列口径（累计净值/前复权…） */
  basis: string | null;
  /** 相关系数列表（|ρ| 降序；候选 = 家庭其余持仓 ∪ 自选） */
  peers: ProAllocationPeer[];
  /** 因样本不足/无波动被跳过的候选只数——诚实披露，不静默丢弃 */
  skipped_count: number;
  /** ρ ≥ 0.8 的只数：账面分散、风险仍集中的部分 */
  high_correlation_count: number;
  caveats: string[];
}

/** 拉取 Pro 模块二风险指标（BIAS + 波动率 + VaR；登录态注入 family_id） */
export function fetchProRisk(symbol: string, assetType?: string | null) {
  return http.request<ApiResponse<ProRiskResult>>(
    "get",
    "/api/products/pro-risk/",
    {
      params: { symbol, asset_type: assetType ?? undefined }
    }
  );
}

/** 拉取 Pro 模块三相关性分析（当前标的 vs 家庭其余持仓与自选；登录态注入 family_id） */
export function fetchProAllocation(symbol: string, assetType?: string | null) {
  return http.request<ApiResponse<ProAllocationResult>>(
    "get",
    "/api/products/pro-allocation/",
    {
      params: { symbol, asset_type: assetType ?? undefined }
    }
  );
}

/**
 * 基金体检证据卡（#1942 → 2026-12-23 迁入 Pro 付费框）。
 *
 * 端点现在是 `GET /api/products/pro-diagnosis/`（需 Pro 权益 `pro-diagnosis`，
 * 未开通回 403 + error_code=1007）。放在本子域（pro）而不是 fund：它是付费模块，
 * 与 `fetchProRisk` / `fetchProAllocation` 同一个权益门禁。
 */
export interface DiagnosisBlockMeta {
  available: boolean;
  reason: string | null;
  source: string | null;
  as_of: string | null;
  age_note: string | null;
}

export interface FundDiagnosisRiskSnapshot extends DiagnosisBlockMeta {
  sharpe: number | null;
  max_drawdown: number | null;
  annual_return: number | null;
  annual_volatility: number | null;
  tracking_error_annual: number | null;
  information_ratio: number | null;
  risk_window: string | null;
  sample_points: number | null;
  basis: string | null;
}

export interface FundDiagnosisRedFlag {
  id: string;
  level: "high" | "mid" | "low";
  title: string;
  detail: string;
  checkup_label: string | null;
  evidence: Record<string, unknown> | null;
}

export interface FundDiagnosisRedFlags extends DiagnosisBlockMeta {
  items: FundDiagnosisRedFlag[];
  label_mapping: Record<string, string[]>;
  unavailable_checks: Array<{ id: string; reason: string }>;
}

export interface FundDiagnosisLayer extends DiagnosisBlockMeta {
  fund_equity_pct?: number | null;
  benchmark_equity_pct?: number | null;
  deviation_pct?: number | null;
  verdict?: string | null;
  threshold_pp?: number | null;
  fund_cr10_pct?: number | null;
  benchmark_cr10_ref_pct?: number | null;
  basis?: string | null;
  basis_label?: string | null;
  report_period?: string | null;
  report_date?: string | null;
  tracking_error_annual?: number | null;
  information_ratio?: number | null;
  excess_return?: number | null;
  interval_excess_pct?: number | null;
  upside_capture?: number | null;
  downside_capture?: number | null;
}

export interface FundDiagnosisBenchmark extends DiagnosisBlockMeta {
  benchmark: {
    code: string | null;
    name: string | null;
    matched_by: string | null;
    available: boolean;
    reason: string | null;
    contract_text: string | null;
    note?: string;
  };
  layers: {
    position: FundDiagnosisLayer;
    concentration: FundDiagnosisLayer;
    tracking: FundDiagnosisLayer;
  };
}

export interface FundDiagnosisFeeTier {
  start_quota?: number;
  end_quota?: number | null;
  start_day?: number;
  end_day?: number | null;
  rate?: number;
  fee_amount?: number | null;
}

export interface FundDiagnosisFeeLedger extends DiagnosisBlockMeta {
  purchase: FundDiagnosisFeeTier[];
  redeem: FundDiagnosisFeeTier[];
  short_term_redeem: DiagnosisBlockMeta & {
    threshold_days: number;
    rate: number | null;
    applies: boolean | null;
    start_day?: number;
    end_day?: number | null;
  };
  ac_balance: DiagnosisBlockMeta & {
    /** 公式是否成立：A 类无销售服务费 / C 类无申购费 ⇒ false（「不适用」≠「缺数据」） */
    applicable?: boolean;
    purchase_fee_rate: number | null;
    service_fee_annual_rate: number | null;
    balance_days: number | null;
  };
  annual_cost: DiagnosisBlockMeta & {
    management_fee: number | null;
    management_fee_pct: number | null;
    custody_fee: number | null;
    custody_fee_pct: number | null;
    sales_service_fee: number | null;
    sales_service_fee_pct: number | null;
    total_annual_rate: number | null;
    total_annual_rate_pct: number | null;
  };
}

/** 情景分布块（块 Bootstrap，`analytics/scenario.py`）：历史日收益的重采样外推。 */
export interface FundDiagnosisScenario extends DiagnosisBlockMeta {
  block_days: number;
  horizon_days: number;
  simulations: number;
  sample_returns: number;
  /** 分位（%，nearest-rank）；available=false 时为 null，不补 0 */
  percentiles_pct: {
    p5: number;
    p50: number;
    p95: number;
  } | null;
  loss_probability_pct: number | null;
  caveats: string[];
}

export interface FundDiagnosisResult {
  fund_code: string;
  fund_name: string;
  as_of: string;
  disclaimer: string;
  risk_snapshot: FundDiagnosisRiskSnapshot;
  red_flags: FundDiagnosisRedFlags;
  benchmark_deviation: FundDiagnosisBenchmark;
  fee_ledger: FundDiagnosisFeeLedger;
  scenario: FundDiagnosisScenario;
  caveats: string[];
}

/**
 * 取基金体检证据卡（红旗 / 基准偏离三层 / 持有成本账 / 情景分布）。
 *
 * 404 = 该代码不是基金；403 + error_code=1007 = Pro 权益未开通
 * （用 `classifyProPanelFailure` 与故障分开，见 `proEntitlement.ts`）。
 */
export function fetchProDiagnosis(symbol: string) {
  return http.request<ApiResponse<FundDiagnosisResult>>(
    "get",
    "/api/products/pro-diagnosis/",
    { params: { symbol } }
  );
}
