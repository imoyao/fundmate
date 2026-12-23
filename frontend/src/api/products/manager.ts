// frontend/src/api/products/manager.ts
// 基金经理档案 / 代表作重仓（#2878 子域拆分；实现逐字搬自 api/products.ts，端点契约勿改）
import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/** 任职基金条目（`/api/products/manager-profile/` 返回） */
/**
 * 展示换算结果（#1970 扩展 · 后端转换层 `services/tenure_display.py`）。
 *
 * **为什么前端不再自己换算**：后端存的是为计算而存的原始值（如从业天数 5125、
 * 规模 307.94），界面要的是给人看的解读（「14 年又 15 天」）。换算收口在后端单点，
 * 改口径不会漏改某个页面 —— 前端再写一次 `÷365` 正是要消灭的那种重复。
 *
 * `basis` 必须被消费：没有口径的数字等于假数字（详见各字段注释）。
 */
export interface TenureDisplay {
  /** 数值年（供前端排序/比较，不用于直接展示） */
  years: number;
  /** 展示文本，如「14 年又 15 天」（与天天基金 F10 口径逐字对齐） */
  text: string;
  /**
   * 口径标记：
   * - `em_days_derived`：由东财「累计从业时间」反推的**首次任职日**，
   *   为**日历跨度**，公转私/ 断档**不扣减**；
   * - `derived_from_start`：由库内任期起始日反推（无东财数据时的降级路径）。
   *
   * ⚠️ `em_days_derived` 的日期有 **±1 天不确定性**（基准日与东财统计截止日
   * 可能差一天，实测跨零点重跑会整体偏移）。故界面**不可**宣称「精确到 X 月 X 日
   * 开始任职」这类精确表述；「从业 N 年」不受影响。
   */
  basis: "em_days_derived" | "derived_from_start";
  /**
   * 溯源原值，由起始日**反算**回的天数（**非数据库原值** —— `managers` 表没有
   * `tenure_days` 列，天数只是入站数据不入库）。与东财原始天数的差异在 **±1 天**内。
   *
   * 仅供审计/展示辅助，**不要当精确溯源使用**。
   */
  raw: number | null;
  start_date: string;
  as_of: string;
}

/** 规模展示值。⚠️ 口径：仅该经理**现任**基金合计，不含已卸任基金 */
export interface ScaleDisplay {
  text: string;
  value: number;
  unit: "亿元";
  basis: string;
}

/** 回报展示值。`value` 带符号（负数为跌），前端按符号选 `--color-rise/fall` */
export interface ReturnDisplay {
  /** 显式带符号，如 `+43.59%` / `-18.52%` */
  text: string;
  value: number;
  basis: string;
}

/** 分年度业绩单行（见基行事 FOF MCP；小数，0.09 = 9%） */
export interface ManagerAnnualRow {
  year: number;
  /** 该年度年化收益（小数，红涨绿跌由前端令牌决定） */
  annual_yield: number;
  /** 该年度最大回撤（源端为负，如 -0.06；展示取绝对值） */
  max_drawdown: number | null;
  /** 该年度累计收益（小数） */
  return_rate: number | null;
}

/**
 * 见基行事 FOF 画像（B 阶段按需懒加载；字段缺失一律 null/空，前端降级为「—」）。
 *
 * 出处契约：FOF 数据展示必须在显著位置原样保留
 * 「数据来源：见基行事MCP（fundfof.com）」——由页脚来源行承担（见 design.md §5.8）。
 */
export interface ManagerFofProfile {
  /** 从业年限（上游 experience_time，如董辰 5.99） */
  fof_experience_years: number | null;
  /** 在管规模（亿元，由上游 net_value 元换算） */
  fof_scale_yi: number | null;
  /** 实际在管基金数 */
  fof_fund_count: number | null;
  /** 履历原文（back_ground），替换设计稿自拟定性判断 */
  fof_bio: string | null;
  /** 分年度业绩（红涨绿跌柱图数据） */
  fof_annual: ManagerAnnualRow[];
  /**
   * 任职以来年化 = (∏(1+annual_yield_i))^(1/n)−1，n = 收益覆盖年数（运行时算，
   * 非从业年限）。分母口径见 design 文档 §4.2；与上「从业年限」窗口不同，勿混用。
   */
  fof_tenure_annualized: number | null;
  /** 数据出处 / 上游更新时间 / 各块数据报告期（生命周期元数据） */
  fof_source: string | null;
  fof_updated_at: string | null;
  fof_as_of: Record<string, string> | null;
}

/**
 * 经理代表作（#1864 · 后端 `manager-profile` 出参 `representative`）。
 *
 * 口径（owner 2026-12-21 拍板）：在任满 1 年 · 权益类优先 · 按任期年化挑选；
 * 年化差 ≤3 个百分点时独立管理优先。**`basis` 只放进问号悬停提示，不铺在页面上**
 * （用户明确说过不要页面上的解释性文字）。
 *
 * 无合格在任段时后端给 `null` —— 前端**不渲染这一格**，不写「—」、不硬凑一只。
 */
export interface ManagerRepresentative {
  fund_code: string;
  fund_name: string;
  /** 基金类型（大类名，如「股票型」「债券型」）；类型未收录为 null */
  fund_type: string | null;
  start_date: string | null;
  /** 任期天数（口径透明） */
  tenure_days: number;
  /** 任期年化（小数，0.12 = 12%）；净值不足两点时为 null（不编数） */
  annualized_return: number | null;
  /** 当前时点是否共管（在任经理数 > 1） */
  is_co_managed: boolean;
  /** 人工手标的代表作标记（真实库几乎全 0） */
  is_classic: boolean;
  /** 口径原文 —— 只喂给问号悬停 */
  basis: string;
}

export interface ManagerProfileFund {
  fund_code: string;
  name: string;
  /** 代表作品标记（来自 fund_managers 关联表） */
  is_classic: boolean;
  /** 任职起止：来自天天基金 F10（#1970 扩展前实测填充率 0%，恒为 null） */
  start_date: string | null;
  end_date: string | null;
  /**
   * 在任标记 = 未记录卸任日（#1970 扩展）。
   *
   * **不能改用东财全量表的「现任基金」**：实测张坤已于 2026-05-22 卸任蓝筹精选，
   * 但 `fund_manager_em` 仍把他列为该基金现任（粗粒度、不含卸任时间）。
   */
  is_active: boolean;
  /** 本基金任期时长（口径见 TenureDisplay.basis） */
  tenure_display: TenureDisplay | null;
}

/** 基金经理资料聚合结果（#1970）。字段缺失一律为 null，前端据此降级为「—」 */
export interface ManagerProfileResult {
  mgr_code: string;
  name: string;
  /** 重名靠公司消歧（库内 119 组重名，最多 6 位同名） */
  company: string | null;
  /** 公司全称（AMAC 公示口径，覆盖低于简称，允许为 null） */
  company_full_name: string | null;
  /** 公司整体管理规模（亿元）。⚠️ 与本人 sum_scale 不同口径，勿当作「占比」解读 */
  company_scale: number | null;
  mgr_type: string | null;
  /**
   * 首次任职日（由 tenure_days 反推落库）。
   *
   * ⚠️ ① 是**职业起点**，不是基金级任职起始（后者在 `funds[].start_date`）；
   * ⚠️ ② 为**误差 ≤1 天的估计值**（基准日与东财统计截止日可能差一天），
   *    不可当精确日期对外表述。
   */
  appointment_date: string | null;
  /** 以下为原始值（亿元 / %），保留供交叉校验；**展示请用 *_display** */
  sum_scale: number | null;
  best_return: number | null;
  avatar_url: string | null;
  // ── 展示档（转换层产出，优先消费这些）──
  /** 从业年限。以**首次任职日**为基准，非各基金任期起算 */
  tenure_display: TenureDisplay | null;
  scale_display: ScaleDisplay | null;
  best_return_display: ReturnDisplay | null;
  /** 任职基金**总数**（非返回条数——列表有 fund_limit 上限，两者不同） */
  fund_count: number;
  /** **已列出条目中**的在任数（受 fund_limit 截断，不是全量在任数） */
  active_fund_count: number;
  funds: ManagerProfileFund[];
  /** 代表作（#1864）；`null` = 无合格在任段，前端不渲染该格 */
  representative?: ManagerRepresentative | null;
  /** 见基行事 FOF 画像（B 阶段；平铺字段，缺失时全部为 null/空，A 阶段行为不变） */
  fof_experience_years?: number | null;
  fof_scale_yi?: number | null;
  fof_fund_count?: number | null;
  fof_bio?: string | null;
  fof_annual?: ManagerAnnualRow[];
  fof_tenure_annualized?: number | null;
  fof_source?: string | null;
  fof_updated_at?: string | null;
  fof_as_of?: Record<string, string> | null;
}

/** 华泰经理评分单维（7 条并列记录之一） */
export interface ManagerScoreDimension {
  /** 稳定 key：overall / profitability / stability / stock_selection / timing / risk_control / individual */
  key: string;
  /** 完整中文名（综合评分 / 盈利能力 / 业绩稳定性 / 选股能力 / 择时能力 / 风险控制 / 个人能力） */
  label: string;
  /** 同类基金池百分位（0~100，越高越靠前；各维度同类池大小不同，不可跨维比较绝对差距） */
  percent: number;
  /** 同类排名（1 起；上游 top） */
  rank: number | null;
  /** 同类池总数（上游 num） */
  peer_count: number | null;
}

/** 华泰经理评分 payload（通道：华泰柏瑞ETF；底层数据商：恒生聚源） */
export interface HtbrScorePayload {
  provider: "htbr";
  channel: string;
  vendor: string;
  /** 上游数据截止日 YYYY-MM-DD */
  as_of: string | null;
  /** 口径，如「全部基金」 */
  type_name: string | null;
  dimensions: ManagerScoreDimension[];
}

/** 天天基金风险指标单格（1/3/5 年等窗口） */
export interface TtfundRiskCell {
  value: number;
  rank: number | null;
  rank_total: number | null;
  end_date: string | null;
}

/** 天天基金经理档案（归一化子集） */
export interface TtfundProfileBlock {
  start_date: string | null;
  experience_years: number | null;
  education: string | null;
  profile_summary: string | null;
  current_fund_count: number | null;
  total_fund_count: number | null;
  /** 在管规模（亿元） */
  total_aum_yi: number | null;
  representative_fund_code: string | null;
  representative_fund_name: string | null;
  representative_fund_type: string | null;
  representative_fund_return_1y: number | null;
  representative_fund_manage_return: number | null;
}

/** 天天基金业绩概览（数值均为百分数，如 6.01 = 6.01%） */
export interface TtfundPerformanceBlock {
  annualized_return: number | null;
  best_return_since_inception: number | null;
  win_rate_vs_benchmark: number | null;
  ytd_return: number | null;
  return_3y: number | null;
  return_5y: number | null;
}

/** 天天基金画像 payload */
export interface TtfundPayload {
  provider: "ttfund";
  manager_id: string | null;
  manager_name: string | null;
  company: string | null;
  as_of: string | null;
  profile: TtfundProfileBlock;
  performance: TtfundPerformanceBlock;
  risk_metrics: Record<string, Record<string, TtfundRiskCell>>;
  risk_disclaimer: string | null;
}

/** 单源状态：未连接 / 需重新授权 / 有数据 / 无数据 / 调用失败 */
/**
 * 单源状态。
 *
 * `pending`（2026-12-23）：该经理还没有任何快照，后端已在**后台**向上游取数
 * （华泰 resolve + image、天天基金画像合计约 12s，远超前端 10s 超时）。
 * 前端收到 pending 时不要报错、也不要让用户点重试——按 2.5s 轮询直到变成
 * `ok` / `empty` / `error` / `auth_required`。
 */
export type ManagerScoreStatus =
  "ok" | "pending" | "not_connected" | "auth_required" | "empty" | "error";

/** 经理评分 / 画像单源结果（华泰 / 天天基金各一条） */
export interface ManagerScoreSource {
  provider: "htbr" | "ttfund";
  label: string;
  /** 当前用户是否已连接该数据源 */
  connected: boolean;
  /** 数据连接页卡片 key（未连接时拼「去连接」地址） */
  connect_card: string;
  status: ManagerScoreStatus;
  message: string | null;
  payload: HtbrScorePayload | TtfundPayload | null;
  as_of: string | null;
  fetched_at: string | null;
}

/** 经理评分 / 画像聚合结果（`GET /api/products/manager-score/`） */
export interface ManagerScoreResult {
  mgr_code: string;
  name: string;
  sources: ManagerScoreSource[];
}

/**
 * 经理评分 / 画像（详情页「经理评分」区块）。
 *
 * 数据走**用户自己的通道**（华泰柏瑞 ETF / 天天基金），未连接时该源
 * `status='not_connected'`、不返回数据；已连接时后端优先读本地持久化快照，
 * `refresh=true` 才重拉一次（「刷新」按钮）。
 *
 * ⚠️ 超时放宽到 60s：显式刷新走同步上游（两次华泰调用 + 一次天天基金，
 * 实测约 12s），全局默认 10s 会在取到数据前就把请求掐掉（2026-12-23）。
 * 首访不需要这么长的等待——那条路径后端直接回 `status='pending'`。
 */
export function getManagerScore(params: {
  mgr_code: string;
  refresh?: boolean;
}) {
  return http.request<ApiResponse<ManagerScoreResult>>(
    "get",
    "/api/products/manager-score/",
    { params, timeout: 60000 }
  );
}

/** 基金经理资料。入参是 mgr_code 而非姓名（库内重名，姓名不是唯一键）。 */
export function getManagerProfile(params: {
  mgr_code: string;
  fund_limit?: number;
}) {
  return http.request<ApiResponse<ManagerProfileResult>>(
    "get",
    "/api/products/manager-profile/",
    { params }
  );
}

/** 代表作重仓单行 */
export interface ManagerHoldingRow {
  rank: number | null;
  stock_code: string;
  stock_name: string | null;
  /** 占净值比例（%） */
  ratio: number | null;
  /** 持仓市值（万元） */
  market_value: number | null;
  /**
   * 占净值比的环比变化（百分点，本期 − 上一期）；不可比时 `null`。
   * 跨口径也成立（`ratio` 两期同定义），但「上期没这只」不等于清仓，见 `delta_key`。
   */
  ratio_delta: number | null;
  /**
   * 环比定性：`add` 增持 / `reduce` 减持 / `hold` 持平 / `new` 新进 / `null` 不可判。
   *
   * ⚠️ `null` **不是**「持平」：季报只披露前十大，上期不在名单里也可能只是掉出前十。
   * 只有上一期是**全量披露**时才会给 `new`。
   */
  delta_key: "add" | "reduce" | "hold" | "new" | null;
}

/**
 * 风格标签（#2044）。
 *
 * - `dim`/`key` 是稳定枚举，前端按 `key` 映射 Badge 样式；
 * - 后端**不返回颜色**（配色由前端令牌决定，硬约束）；
 * - 数据不足的维度**缺席**而非 null——`style_labels` 里找不到该 `dim` 即该维度
 *   无数据，展示层按维度缺席处理（不渲染占位徽章）。
 */
export interface StyleLabel {
  /** 维度：`concentration` 持仓集中度 / `industry` 行业集中度 / `size` 市值风格 */
  dim: string;
  /** 稳定标签枚举，如 `concentration_high` / `size_large` */
  key: string;
  /** 中文短文案，如「持仓高集中」 */
  label: string;
  /** 可解释依据，如「前十大重仓占净值 65.8%，全库 P80」（hover/副文本展示） */
  basis: string;
}

/** 代表作前十大重仓结果（#1970 扩展 · `manager-holdings` 端点） */
export interface ManagerHoldingsResult {
  fund_code: string | null;
  fund_name: string | null;
  /** 报告期，如 2026Q2 */
  report_period: string | null;
  /** 报告期截止日 */
  report_date: string | null;
  /** 口径：`full` 全量披露 / `top10` 季报前十大 */
  basis: "full" | "top10" | null;
  /**
   * 口径中文标签，**必须展示**。
   *
   * 为什么：用户看到「十大重仓」时需要知道这是季报口径（只披露了 10 只）
   * 还是半年报全量，否则会把「只披露 10 只」误读成「只买了 10 只」。
   */
  basis_label: string | null;
  /** 前 N 大合计占净值比（集中度锚点） */
  total_ratio: number | null;
  rows: ManagerHoldingRow[];
  /** 风格标签（#2044）：纯函数判据 + 全库标定阈值，数据不足维度缺席 */
  style_labels: StyleLabel[];
  /** 无数据时的原因（固定契约：rows 为空即无数据，不是接口错误） */
  empty_reason?: string;
}

/**
 * 代表作前十大重仓。入参与 manager-profile 一致（mgr_code 而非姓名）。
 *
 * 为什么独立端点：重仓要按 fund_code 查最新报告期，是独立重查询；
 * 经理区块首屏并不总需要它，拆开后前端可按需决定发不发。
 */
export function getManagerHoldings(params: {
  mgr_code: string;
  fund_limit?: number;
}) {
  return http.request<ApiResponse<ManagerHoldingsResult>>(
    "get",
    "/api/products/manager-holdings/",
    { params }
  );
}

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

export interface ManagerCorrelationBlock {
  available: boolean;
  window?: { start: string; end: string };
  codes?: string[];
  pairs?: ManagerCorrelationPair[];
  insufficient?: string[];
  min_sample_days?: number;
  truncated_funds?: number;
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
  conclusion: ManagerConclusionBlock;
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
}) {
  return http.request<ApiResponse<ManagerDeepAnalysisResult>>(
    "get",
    "/api/products/manager-deep-analysis/",
    { params }
  );
}
