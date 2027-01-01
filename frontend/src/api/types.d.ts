// src/api/types.d.ts
/** 后端统一响应格式 */
export interface ApiResponse<T> {
  data: T;
  message: string;
}

/** 后端错误响应格式 */
export interface ApiError {
  error: {
    code: string;
    message: string;
  };
}

/** 持仓记录 */
export interface Position {
  id: number;
  symbol: string;
  name: string | null;
  market: string;
  type: string;
  account_name: string;
  quantity: number;
  avg_price: number;
  currency: string;
  current_price: number;
  trade_date: string;
  notes: string | null;
  created_at: string;
  updated_at: string;
  type_label?: string;
  market_label?: string;
  allocation_label?: string;
  /** 所属账户 ID：后端 PositionOut 会输出（group_by 路径必含），分页路径可能缺失 */
  ledger_id?: number | null;
  /**
   * 所属组合 ID（D20 持仓级组合）：后端 `PositionOut.portfolio_id` 输出。
   *
   * **语义分三态，展示层必须区分**：
   * - 具体数字 = 用户显式指派到该组合；
   * - `null` = 未指派，归到哪个组合由**账户默认组合继承**决定（改派前的常态）；
   * - `undefined` = 响应里没有这个字段（接口未升级 / 旧缓存）→ 视为「未知」，
   *   **不得当成 `null` 渲染成「随账户」**，否则会把「不知道」谎报成「继承」。
   */
  portfolio_id?: number | null;
  /**
   * 该持仓是否计入组合（D20 二期开口项 4）：由后端 `enrich_position_dict` 现算下发，
   * `= not should_exclude_from_investment(position)`。
   *
   * **为什么必须由后端下发**：判据是 `core/asset_types.EXCLUDED_ASSET_TYPES`
   * （货基 / 逆回购 / 现金），该集合的单一真相源在后端常量；前端硬编码三个值等于抄
   * 第二份真相源，集合一变就漂移（与 #1171 枚举一致性纪律冲突）。
   *
   * 语义：`false` = 类现金资产，`build_portfolio_holdings` 会把它从组合持仓里滤掉，
   * 故「所属组合」列即便显示组合名也永远在组合页看不到——**改派是无效交互**，
   * 前端据此渲染「— 不进组合」并禁用改派。
   *
   * `undefined` = 响应里没有该字段（旧缓存 / 其他接口的行），**不得当成 `false`**：
   * 那会把所有持仓都标成「不进组合」。
   */
  in_portfolio?: boolean;
  /** 配置目标：后端 PositionOut 可能输出，前端不保证 */
  allocation?: string | null;
  /** 首次确认日期：group_by 路径必含，分页路径可能缺失 */
  confirm_date?: string | null;
  /**
   * 市值 / 盈亏：由后端 `services/common/position_presenter.enrich_position_dict` 现算产出
   * （#1174 已收口到唯一市值口径 `position_valuation.market_value_cents`），**非落库列**。
   * 标为可选，是因为取不到时按 0 处理，不谎报必有。
   *
   * 2026-10-10 复核更正：原注释称「enrich_position_dict 目前不产出这两个字段（已知 bug，
   * 见 Inventory 表格 :262/:270）」——**该说法不成立**。该函数 L38-45 明确产出两者，
   * 后端 `tests/domains/test_positions.py:948` 亦有断言。原注释指向的 Inventory 表格
   * 那条路径是否另有问题，不在 #2005 范围，未复核。
   */
  market_value?: number;
  pnl?: number;
  /**
   * 当日盈亏（#2007）= `(现价 − 上一确认价) × 数量`，单位**元**（与 `pnl` 同）。
   * `null` = 没有基准价（后端 `prev_close` 为空）→ 展示层降级「—」，
   * **不得当 0 用**：0 会被读成「今天一分没涨没跌」，而真相是没数据。
   * 由 `services/common/position_presenter.enrich_position_dict` 现算产出，非落库列。
   */
  day_pnl?: number | null;
  /**
   * 当日盈亏率（#2007）：单位与后端既有 `pnl_rate` **逐字一致 —— 百分数**
   * （10 表示 10%），所以这里不再 ×100。`null` = 没有基准价。
   */
  day_pnl_rate?: number | null;
  /** 上一确认价（元）；`null` = 未取到（#2007）。当日盈亏的基准 */
  prev_close?: number | null;
  /** `current_price` 对应的交易日（`YYYY-MM-DD`）；`null` = 未知（#2007） */
  price_date?: string | null;
  /**
   * 当日确认口径是否已定型（#2210）：true = `price_date` 即今天，「已确认」已是当日值，
   * 展示层据此隐藏估值副行；`null` / 缺省 = 未知，不隐藏。
   * **状态 = 后端字段契约**，前端禁止拿 `price_date` 与今天比对自行推断。
   */
  settled_today?: boolean | null;
  /**
   * 持仓天数：后端 `PositionOut.holding_days` 的派生字段（#862）。
   * 此前前端类型漏声明，导致详情页「我的持仓」拿不到、也就一直没展示（#2005 补）。
   */
  holding_days?: number | null;
}

/** 持仓分页列表请求参数（对齐后端 list_positions） */
export interface PositionListParams {
  page?: number;
  per_page?: number;
  /**
   * 按产品代码过滤（#1966）：详情页「我的持仓」区块取数用，后端下推到 SQL。
   * 同时匹配展示形态与归一身份键，故 `SZ000001` 与 `000001.SZ` 视为同一只产品。
   */
  symbol?: string;
  /** 市场消歧：同码跨市场时与 symbol 组合使用 */
  market?: string;
  /** 按关联账户ID精确过滤；传字符串 'null' 表示仅查未归档持仓（对齐后端 views.py） */
  ledger_id?: string | number;
  /**
   * 按**组合**过滤（D135，与 `ledger_id` 互斥，同传后端 400）。
   * 归属按持仓判定：显式 `positions.portfolio_id` 覆盖账户继承——不能按成员账本过滤。
   */
  portfolio_id?: number;
  /**
   * 按家庭成员过滤（#1173）：持仓经账户间接归属
   * （`Position.ledger_id → Ledger.owner_member_id`），后端下推到 SQL。
   * 未绑定账户的持仓不命中。
   */
  member_id?: number;
}

/** 持仓分页响应（对齐后端分页信封：{ data, total, page, per_page, message }） */
export interface PositionListResponse {
  data: Position[];
  total: number;
  page: number;
  per_page: number;
  message: string;
}

/**
 * group_by=account 响应（#2372：键为 ledger_id 字符串，"unfiled"=未归档持仓，
 * 对齐后端 { data: {ledger_id: [position_dict]}, message }；账户名是可编辑字段，不做键）
 */
export interface PositionGroupedResponse {
  data: Record<string, Position[]>;
  message: string;
}

/** 持仓关联交易明细（后端 /<id>/transactions/ 返回项） */
export interface PositionTransaction {
  id: number;
  position_id?: number | null;
  trade_date: string | null;
  txn_type: string;
  /** 展示类型（设计 §3.4）：转换腿 = convert，其余等于 txn_type */
  display_type?: string | null;
  /** 转换腿的组信息；非转换腿为 null */
  conversion?: import("@/api/transactions").ConversionMeta | null;
  /** 分红方式（仅 dividend 行）；非分红为 null */
  dividend_mode?: import("@/constants").DividendMode | null;
  /** 配对再投买入的净值（元）/ 份额（份）；非再投为 null */
  reinvest_nav?: number | null;
  reinvest_shares?: number | null;
  quantity: number;
  price: number;
  amount: number;
  notes: string | null;
}

/** 交易规则校验结果（后端 /validate/ 返回 { valid, message }） */
export interface TradeValidationResult {
  valid: boolean;
  message: string;
}

/** 创建持仓请求体 */
export interface PositionCreate {
  symbol: string;
  name?: string;
  market: string;
  type: string;
  /** 交易场所 EXCHANGE/OTC（#1662）：缺省时后端按 type 推断（见 constants/market.ts） */
  venue?: string;
  /**
   * 成交价口径 market/nav/cost（转托管设计 §3）：区间与整手校验只对 market 生效。
   * 场外申购（裸码 + fund）由 buyFormPayload 派生显式传 nav。
   */
  price_basis?: string;
  account_name?: string;
  ledger_id?: number | null;
  quantity: number;
  avg_price: number;
  currency?: string;
  trade_date: string;
  fee?: number;
  confirm_date?: string;
  notes?: string;
  op_type?: string;
  /**
   * 关联持仓 ID（`bond_redeem` 必传）：兑付是「对某一行持仓清零」，
   * 与买入那种「按身份键找或建」不同——不传会走 `process_orphan_bond_redeem`
   * 的孤儿路径，找不到持仓就记不出清仓。
   */
  position_id?: number;
  source?: string;
  /**
   * 幂等键：手动记账时由前端按「提交意图」生成并落到 import_hash。
   * 服务端 UNIQUE(ledger_id, import_hash) 据此拦截网络超时重发导致的重复写入；
   * 两个不同的提交意图（如同一天同一基金同金额买了两笔）天然拥有不同键，互不误杀。
   */
  import_hash?: string;
  /**
   * 净值缺失先记账：当日净值未发布/拉取失败时置 true，
   * 后端按最近净值占位建仓并标 entry_status='pending_nav'，官方净值到位后自动回填份额与成本。
   */
  nav_pending?: boolean;
  /** 待回填目标净值日 YYYY-MM-DD（actualNavDate，缺省取 trade_date） */
  nav_date?: string;
  /** 份额由用户手动填写（回填只校正净值与成本，不覆盖份额） */
  shares_manual?: boolean;
  /**
   * 计价模式（#1174 双态）：nav=份额×净值（默认）/ balance=直接余额。
   * 投顾组合（type='portfolio'）**必须** balance —— 它没有份额与净值，
   * 市值只能靠人工录入金额（D70 / #2740）；后端对 nav 直接报错。
   */
  valuation_mode?: "nav" | "balance";
  /** 交易金额（元）：balance 模式下即本次记账的市值增量 */
  amount?: number;
  /**
   * 兑付到账净额（元，`op_type='bond_redeem'` 专用）：交割单的「发生金额」。
   *
   * 金额口径**优先于** `avg_price × quantity`——兑付行的 `price` 只是券商给的成交均价
   * （通常等于面值 100），利息与代扣税都在净额里；用乘法记会把利息静默丢掉
   * （`position_bond_command` 文件头「三处刻意不同」第 1 条）。
   * 只传净额、`avg_price` 传 0 时，后端按「净额 ÷ 张数」反算流水单价。
   */
  net_amount?: number;
  /**
   * 兑付子类型（`op_type='bond_redeem'` 可选）：maturity=到期兑付 / force_redeem=强赎 / put=回售。
   * 后端存 `transactions.extra.redeem_kind`，用于区分同一兑付操作下的三种退出原因。
   */
  redeem_kind?: "maturity" | "force_redeem" | "put";
}

/**
 * 持仓变更预览（`POST /api/positions/preview/`，只读）。
 *
 * 后端不另算一套：它在同一会话里真实跑一遍写路径再回滚，所以这里的数字与提交后
 * 落库的结果**逐字一致**。业务校验失败也返回 200（`valid:false` + `error`），
 * 因为用户还在输入，中间态不完整是常态而不是错误。
 */
export interface PositionPreviewPosition {
  id: number | null;
  symbol: string | null;
  name: string | null;
  asset_type: string | null;
  quantity_before: number;
  quantity_after: number;
  avg_price_before: number | null;
  avg_price_after: number | null;
  /** 本次会把持仓清零（清仓型操作） */
  cleared: boolean;
  /** 本次会新建一笔持仓（库里原本没有） */
  created: boolean;
}

export interface PositionPreviewCash {
  /** 账户现金净变化：received − paid − fee */
  net: number;
  /** 入账毛额（卖出 / 分红 / 兑付的回款） */
  received: number;
  /** 出账毛额（买入 / 取出 / 派生自动申购） */
  paid: number;
  fee: number;
  direction: "in" | "out" | "none";
}

export interface PositionPreviewTxn {
  type: string;
  /** 派生腿：不是本笔主操作带出来的（如卖出回款自动申购） */
  derived: boolean;
  trade_date: string | null;
  quantity: number;
  price: number;
  amount: number;
  fee: number;
  realized_pnl: number;
}

export interface PositionPreviewWarning {
  code: string;
  message: string;
}

export interface PositionPreview {
  valid: boolean;
  op_type: string;
  /** 校验失败时的原文，与提交被拒时同一句 */
  error: string | null;
  position: PositionPreviewPosition | null;
  cash: PositionPreviewCash | null;
  /** 已实现盈亏（元）；null = 该操作不产生 */
  realized_pnl: number | null;
  transactions: PositionPreviewTxn[];
  warnings: PositionPreviewWarning[];
}

/** 更新持仓请求体 (PATCH，所有字段可选) */
export interface PositionUpdate {
  name?: string;
  account_name?: string;
  ledger_id?: number | null;
  /**
   * 改派持仓所属组合（D20）。后端 `PositionUpdate.portfolio_id` + `resolve_portfolio_change`。
   * 传具体 ID = 指派；传 `null` = 解除指派、退回账户默认组合继承。
   * **不传该键与传 `null` 语义不同**（前者不动，后者显式清空）——后端按
   * `exclude_unset` 区分，所以「跟随账户」必须显式传 `null`，不能省略。
   */
  portfolio_id?: number | null;
  quantity?: number;
  avg_price?: number;
  current_price?: number;
  currency?: string;
  trade_date?: string;
  notes?: string;
}

/** 仪表盘聚合数据 */
export interface SummaryData {
  total_assets_cny: number;
  total_pnl_cny: number;
  total_liabilities_cny: number;
  net_assets_cny: number;
  /**
   * 负债率（%）= 总负债 ÷ 总资产，后端 `summary_service.ratio_pct` 直出。
   *
   * 首页卡「负债」那一格只展示这个比率而不是染色的绝对值：负债不是亏损，
   * 涨跌色（红涨绿跌）在这里语义会**反转**（负债增加是坏事，但红色代表上涨）。
   * null = 总资产为 0（**不是 0%**——0% 会被读成「一分钱负债都没有」）。
   */
  liability_ratio: number | null;
  /**
   * 买入侧手续费合计（元）。`total_pnl_cny` **已扣掉**这个数（卖出费早在已实现
   * 盈亏里扣过，不在这里重复）。仅用于解释「为什么盈亏比想象中的少」，
   * 不要再从 `total_pnl_cny` 里减第二次。
   */
  buy_fee_cny?: number;
  market_distribution: Record<string, number>;
}

/** 删除/解绑类端点的通用响应（data 为 null 或空对象，调用方通常只关心 message） */
export interface DeleteResponse {
  data: null | Record<string, never>;
  message: string;
}

// ── 自选资产实体（#965 P1「类型集中」）──
// 从 `api/watchlist.ts` 迁入：这些实体被 31 个模块跨文件复用，与请求函数混放会让
// 读代码时分不清「这是接口返回的数据形状」还是「这是请求的入参」。

export interface WatchlistItem {
  /** 自选记录 id；持仓分组返回的虚拟行（真实持仓聚合）无自选记录，恒为 null，前端据此禁用行操作 */
  id: number | null;
  symbol: string;
  market: string;
  asset_type: string;
  venue: string;
  status: string; // HOLDING / WATCHING
  favorite: boolean;
  favorite_at: string | null;
  /** 下次复盘提醒日期（未竟之蹊卡片底部复盘提醒，用户可设） */
  next_review_date?: string | null;
  is_pinned: boolean;
  pinned_at: string | null;
  add_reason: string | null;
  notes: string | null;
  /** 笔记摘要（仅 favorites 接口下发，后端截断 80 字） */
  notes_summary?: string | null;
  /**
   * 业务键（#3855）：`symbol|market|venue|asset_type`（后端按 `asset_identity` 归一）。
   * 持仓行没有自选行时 `id` 为 null，行操作改用它调 `/api/asset-metadata/`。
   */
  metadata_key?: string | null;
  /** 业务键四段（与 `metadata_key` 同源，写元数据时直接回传） */
  metadata_identity?: {
    symbol: string;
    market: string;
    venue: string;
    asset_type: string;
  } | null;
  created_at?: string;
  updated_at?: string;
  display_name: string;
  group_ids: number[];
  /** 所属分组名称列表（后端 enrich，#1332 所属分组列与排序用） */
  group_names?: string[];
  tag_ids: number[];
  current_price?: number;
  change_pct?: number;
  /**
   * 当日盈亏的分母：同一口径下的上一个价点（场内 = 上一交易日收盘价，
   * 场外基金 = 上一交易日单位净值）。后端 `compute_latest_quote` 下发（#2640）；
   * null = 历史价点不足两根，前端「当日盈亏」列降级 `—`（不是 0）。
   */
  prev_close?: number | null;
  /**
   * 最新价 / 涨跌幅的数据日期（YYYY-MM-DD，后端 enrich，#1104）。
   * 有值 = 该价格来自「最近交易日收盘价 / 确认净值」；null = 无行情、回退持仓快照。
   */
  price_as_of?: string | null;
  position_market_value?: number;
  /** 真实持仓统计（后端 enrich，positions 表汇总；区别于迁移透传的 cost_price/quantity） */
  holding_quantity?: number | null; // 真实持仓数量（份/股）
  holding_cost_price?: number | null; // 加权成本均价（元）
  holding_pnl?: number | null; // 持仓收益（元）
  holding_pnl_percent?: number | null; // 持仓收益率（%）
  price_at_added?: number | null; // 添加自选日最近交易日收盘价（元）
  type_label?: string; // 资产类型中文标签（后端动态字段）
  /** 基金小类（股票型 / 混合型 / 指数型…）；后端展示字段 enrich，仅 asset_type=fund 有值（#1864） */
  fund_type?: string | null;
  /** P6-3 深度证据摘要（#4196）：机构占比 / 经理自持 / 资金加权差 / 证据完备度；仅基金行有值 */
  evidence?: {
    coverage: string;
    available: boolean;
    period: string | null;
    institution_ratio: number | null;
    manager_holding_range: string | null;
    manager_holding_lower_wan: number | null;
    profitable_investor_ratio: number | null;
    weighted_avg_nav_profit_rate: number | null;
    nav_growth_rate: number | null;
    weighted_minus_time_pp: number | null;
    weighted_gap_reason: string | null;
    alignment_disclosed: boolean;
    evidence_completeness: {
      covered: number;
      total: number;
      coverage: string;
      missing: string[];
      basis: string;
      reason: string | null;
    };
    basis: string;
    alignment_basis: string;
    reason: string | null;
  } | null;
  /** 投顾组合补充信息（后端 enrich，仅 AdvisorPortfolio 命中时有值；普通标的恒 null）。
   *  供产品列渲染分层信息行「平台 · 主理人 · 策略」，避免与代码/类型/标签挤一行 */
  advisor_platform?: string | null; // QIEMAN/DANJUAN/QIANGUNGUN/TIANTIAN/YINGMI
  advisor_host?: string | null; // 主理人
  advisor_strategy_type?: string | null; // 策略类型（均衡/进取/稳健）
  advisor_org_name?: string | null; // 主理人所属机构/平台方
  // ── 且慢组合补充指标与策展元数据（#1468）──
  // 指标部分来自 GetStrategyDetails 实时抓取，策展部分来自后端 advisor_catalog 注册表。
  // 仅 asset_type=portfolio 且 AdvisorPortfolio 命中时有值，其余恒 null。
  return_1d?: number | null; // 近1日收益(%)
  return_1q?: number | null; // 近1季度收益(%)
  return_6m?: number | null; // 近半年收益(%)
  volatility?: number | null; // 年化波动率(%)
  sharpe_ratio?: number | null; // 夏普比率
  advisor_allocation?: string | null; // 配置目标 key（liquid/stable/longterm/...）
  advisor_allocation_label?: string | null; // 配置目标中文标签（活钱/稳健底仓/长期增值/...）
  advisor_product_type?: string | null; // 产品类型（货币/货币+/纯债/固收+/平衡/权益(偏股)）
  advisor_strategy_summary?: string | null; // 策略简介（短）
  advisor_nav?: number | null; // 组合最新净值
  advisor_nav_date?: string | null; // 净值日期（YYYY-MM-DD）
  advisor_source_url?: string | null; // 组合官方页面链接
  manager_company?: string | null; // 基金经理所属基金公司（仅 asset_type=manager 有值）
  // ── 基金经理品类视图指标（#1864 / #4022）──
  // 仅 asset_type=manager 有值，其余恒 null / 空数组。
  manager_tenure_display?: string | null; // 从业年限展示文本（如「14 年又 15 天」）
  manager_best_return_display?: string | null; // 现任基金最佳回报展示文本（带符号，如「+43.59%」）
  manager_representative_funds?: string[]; // 代表作基金名（旧口径：is_classic 优先，最多 5 只）
  // 品类视图统一表（#4022）：综合评分取本地 manager_score(htbr) 的 overall 独立记录，
  // 不是前端加权总分；任职年化 / 在管基金数来自天天 ttfund 画像；缺失保持 null。
  manager_score_percent?: number | null; // 综合评分百分位（0-100）
  manager_score_rank?: number | null; // 综合评分同类排名
  manager_score_peer_count?: number | null; // 综合评分同类样本数
  manager_score_as_of?: string | null; // 综合评分数据截止日（YYYY-MM-DD）
  manager_annualized_return?: number | null; // 任职年化（%，天天基金）
  manager_scale?: number | null; // 在管规模（亿元）
  manager_fund_count?: number | null; // 当前在管基金数
  manager_max_drawdown_3y?: number | null; // 近3年最大回撤幅度（%，天天 ttfund）
  manager_sharpe_3y?: number | null; // 近3年夏普比率（天天 ttfund）
  manager_volatility_3y?: number | null; // 近3年波动率（%，天天 ttfund）
  /** 权威代表作（build_manager_representative）；无合格在任段时为 null */
  manager_representative?: {
    fund_code?: string | null;
    fund_name?: string | null;
    fund_type?: string | null;
    start_date?: string | null;
    tenure_days?: number | null;
    /** 任期年化，小数比率（0.1234 = 12.34%） */
    annualized_return?: number | null;
    is_co_managed?: boolean | null;
    is_classic?: boolean | null;
    basis?: string | null;
  } | null;
  /** 代表作投资风格标签（#2044 纯函数判据，#4024 默认隐藏可选列） */
  manager_style_labels?: {
    dim?: string;
    key?: string;
    label?: string;
    basis?: string;
  }[];
  // ── 资金面（#watchlist 资金面卡 / 个股主力净流入 + 所属板块）──
  // 前端实时源（东财资金流）注入，**非后端字段**；后端忽略多余属性。
  main_inflow?: number | null; // 主力净流入（元），红=净流入 / 绿=净流出（A 股习惯）
  sector?: string | null; // 所属行业 / 板块名（东财 f100）
  // ── 个股估值（#4035：stock_valuations 每日落库，仅 asset_type=stock 有值）──
  // 口径同 Wind 股票域：PE(TTM) / PB(LF) 当前值 + 近 5 年历史分位（0–100，越大越贵）；
  // 亏损股负 PE 由适配器丢弃为 null（前端显 —，不写 0）。
  stock_pe?: number | null; // PE(TTM) 当前值
  stock_pb?: number | null; // PB(LF) 当前值
  stock_pe_percentile?: number | null; // PE 近 5 年历史分位（%）
  stock_pb_percentile?: number | null; // PB 近 5 年历史分位（%）
  stock_valuation_date?: string | null; // 估值交易日（YYYY-MM-DD）
  // ── 可转债条款（#1285 消费侧 / #1393）──
  // 仅 asset_type=bond 且后端 convertible_bond_terms 命中时有值，其余 null。
  // 数据源：集思录强赎（bond_cb_redeem_jsl）+ 东财基本信息（bond_zh_cov），免 cookie。
  bond_convert_price?: number | null; // 转股价（元）
  bond_convert_value?: number | null; // 转股价值（元）
  // ── 可转债品类视图补充列（#4022）──
  bond_price?: number | null; // 转债价格（元，convertible_bond_terms.price）
  // 双低 = 转债价格 + 转股溢价率（百分数）；任一缺失为 null（前端显 `—`，不用 0 兜底）
  bond_double_low?: number | null;
  bond_premium_rate?: number | null; // 转股溢价率（%）
  bond_force_redeem_price?: number | null; // 强赎触发价（元）
  bond_redeem_count?: number | null; // 强赎天计数（已达）
  bond_redeem_required?: number | null; // 强赎触发所需天数
  bond_redeem_status?: string | null; // 强赎状态
  bond_rating?: string | null; // 信用评级
  bond_maturity_date?: string | null; // 到期日（前端据此算剩余年限）
  bond_remain_size?: number | null; // 剩余规模（亿元）
  bond_issue_size?: number | null; // 发行规模（亿元）
  bond_stock_name?: string | null; // 正股名称
  // ── 可转债条款增强（#1400 / #2575）──
  // 数据源：东财 RPT_BOND_CB_LIST 批量报表口（带 quoteColumns），免 cookie。
  bond_stock_pb?: number | null; // 正股市净率 PB（覆盖 99.1%）
  // 到期税前收益 YTM（%）：**单利年化持有到期总回报**，口径同集思录（非 IRR）。
  // 深度价内债后端**不出此值**（持有到期不成立，算出来是 -500% 这类无意义数）→ null。
  bond_ytm?: number | null; // 到期税前收益 YTM（%）
  // ── 可转债下修历史（#2585 PR2）──
  // 仅 asset_type=bond 且后端 convertible_bond_adjust_logs 命中时有值
  // （job 已抓过该券且确有下修记录）；未落库 / 确无下修记录均为 null → 显 `—`。
  // 「日期 / 底价」取自**最近一次**下修——底价随每股净资产逐次变化，只随最新事件下发。
  bond_adjust_count?: number | null; // 下修次数（落库记录条数）
  bond_last_adjust_date?: string | null; // 最近下修日（最近一次股东大会日，YYYY-MM-DD）
  bond_adjust_floor_price?: number | null; // 最近一次下修的底价（元）
  // ── 指数估值（#1285 消费侧「指数」品类 / #1394）──
  // 仅 asset_type=index 且后端 index_valuations 命中时有值；来源中证官方（免 cookie）。
  index_pe?: number | null; // 市盈率（官方列「市盈率1」）
  index_pe_2?: number | null; // 市盈率2（官方列名，口径以官方为准）
  index_dividend_yield?: number | null; // 股息率(%)（官方列「股息率1」）
  index_valuation_date?: string | null; // 估值日期（口径透明：展示「截至 X」）
  // ── 基金最大回撤（#1285 消费侧「基金」品类 / 设计 §3.10）──
  // §3.10 要求「存口径元数据，不只存数字」，故口径项随值一并下发，由前端展示。
  fund_max_drawdown?: number | null; // 最大回撤(%)，负值
  fund_max_drawdown_basis?: string | null; // current_tenure|prev_tenure|fixed_3y|insufficient
  fund_max_drawdown_window?: string | null; // 窗口描述（如「近3年」）
  fund_max_drawdown_as_of?: string | null; // 序列最后净值日（「截至」）
  // ── 基金品类视图指标（#4022）──
  // 仅 asset_type=fund 有值；收益均为百分数（累计净值口径，缺失 null → 显 `—`）。
  fund_managers?: {
    code?: string | null;
    name?: string | null;
    is_current?: boolean;
  }[];
  fund_return_1m?: number | null; // 近1月收益（%）
  fund_return_1y?: number | null; // 近1年收益（%）
  fund_return_3y?: number | null; // 近3年收益（%）
  fund_return_ytd?: number | null; // 今年以来收益（%）
  fund_annualized_3y?: number | null; // 近3年年化（%，覆盖不足365天为 null）
  fund_scale?: number | null; // 基金规模（亿元）
  fund_company?: string | null; // 基金公司简称
  fund_morningstar_rating?: number | null; // 晨星星级评级 1-5（本地库可能未覆盖）
  fund_dominant_style?: string | null; // 当前主导风格
  fund_equity_position?: number | null; // 近似股票仓位（%）
  fund_sharpe_peer_percentile?: number | null; // 同类夏普分位（0-100，越大越好）
  fund_manager_tenure_return?: number | null; // 现任经理任期年化（%，两点口径，覆盖不足365天为 null）
  // ── 跨渠道关联（#1285 设计 §3.8）：数量角标 + 浮层明细 ──
  // link_type 两类：index_etf（指数↔场内 ETF）、etf_feeder（场内 ETF↔场外联接）。
  // 实测 akshare 无「跟踪标的」字段，关联靠名称匹配，落库口径覆盖率约 66.4%。
  link_count?: number | null;
  links?: { code: string; name: string | null; link_type: string | null }[];
}

/**
 * 首页自选摘要行（#1954）。
 *
 * 口径与 `WatchlistItem` 的对应字段严格一致（同源 enrich），差异只有一处：
 * 无持仓时 `position_market_value` 是 `0.0`（非 null），而持仓三项为 `null`。
 */
export interface HomeSummaryItem {
  id: number;
  symbol: string;
  display_name: string;
  is_pinned: boolean;
  current_price: number | null;
  change_pct: number | null;
  /** 最新价 / 涨跌幅的数据日期（#1954，与自选列表 price_as_of 同义） */
  price_as_of?: string | null;
  position_market_value: number;
  status: string;
  /** 资产类型（小写枚举），用于价格精度判定 */
  asset_type?: string | null;
  venue: string;
  /** 资产类型中文标签（后端下发，#1954；此前缺失导致产品列不显示类别） */
  type_label?: string | null;
  /** 真实持仓统计（后端 enrich，与自选列表同源）；无持仓时为 null */
  holding_quantity?: number | null;
  holding_cost_price?: number | null;
  holding_pnl?: number | null;
  holding_pnl_percent?: number | null;
}

// 分组相关
export interface WatchlistGroup {
  id?: number;
  key?: string; // 系统分组专用
  name?: string; // 自定义分组专用
  label?: string; // 系统分组专用
  color: string | null;
  sort_order?: number;
  is_system: boolean;
  is_visible?: boolean;
  entity_type?: string;
  count: number; // 新增：资产数量
}

// ---------- 标签相关 ----------
export interface WatchlistTag {
  id: number;
  name: string;
  color: string | null;
}
