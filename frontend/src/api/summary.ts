// src/api/summary.ts
import { http } from "@/utils/http";
import type { ApiResponse, SummaryData } from "./types";

const BASE_URL = "/api/summary/";

/**
 * 获取首页仪表盘聚合数据。
 * `memberId`（#1173）：按家庭成员切片；不传 = 家庭级全量。
 */
export function getSummary(memberId?: number) {
  return http.request<ApiResponse<SummaryData>>(
    "get",
    BASE_URL + (memberId ? `?member_id=${memberId}` : "")
  );
}

/** 桑基图数据 */
export type SankeyData = {
  nodes: Array<{ name: string; itemStyle?: { color: string } }>;
  links: Array<{ source: string; target: string; value: number }>;
};

/**
 * 资金流动汇总（#2616 账户级 / #2681 组合级，金额一律**元**）。
 *
 * 口径（`docs/spec/cashflow-layers.md`）：
 * - L1 只有 `deposit` / `withdraw`（钱跨出账户）；买入/卖出是账户内部换形态，**不**计入；
 * - `net_invested = deposit − withdraw`，恒为「自开户以来」，**不随区间变化**——
 *   切区间就看「累计 0」会把累计语义毁掉；
 * - 组合级 = Σ 成员账本 L1，**组合内互转已由后端抵消为 0**（否则累计入金会被搬运抬高）；
 * - `end_asset = market_value + cash_residual`，`cash_residual` 是**推导值**（不是对账单）；
 * - `has_deposit_record = false` 时净投入恒 0，页面必须提示「未录入金」而不是展示成「没赚钱」。
 */
export type CashFlowTotals = {
  deposit: number;
  withdraw: number;
  net_invested: number;
  /** 现金残差（推导值）。**家庭级为 null**——合并后缺一笔入金就会变成大额负数 */
  cash_residual: number | null;
  /** 期末持仓市值（净值线末值，持仓市值口径） */
  market_value: number;
  /** 期末资产 = 期末市值 + 现金残差；家庭级为 null（不推导现金残差） */
  end_asset: number | null;
  /** 累计收益 = 期末资产 − 净投入；家庭级为 null（同上） */
  total_return: number | null;
  has_deposit_record: boolean;
};

export type CashFlowPoint = {
  date: string;
  /** 缺价日为 null——**不得补 0**，曲线断开比画成持平诚实 */
  net_worth: number | null;
  cum_net_invested: number;
  state?: string;
};

export type CashFlowItem = {
  date: string;
  direction: "in" | "out";
  amount: number;
  asset_type?: string | null;
  symbol?: string | null;
};

export type CashFlowMonth = {
  month: string;
  deposit: number;
  withdraw: number;
  net: number;
};

/** 资金流动汇总（家庭级 / 账户级 / 组合级同一份结构，用 `scope` 区分） */
export type CashFlow = {
  scope: "ledger" | "family" | "portfolio";
  /** 家庭级 / 组合级为 null */
  ledger_id: number | null;
  /** 家庭级 / 账户级为 null */
  portfolio_id: number | null;
  start_date: string;
  end_date: string;
  /** 「投资以来」起点（作用域内最早一笔资金流水）；无流水为 null */
  first_txn_date: string | null;
  totals: CashFlowTotals;
  external_flows: CashFlowItem[];
  monthly: CashFlowMonth[];
  net_worth_series: CashFlowPoint[];
  coverage: {
    has_any_price: boolean;
    days: number;
    missing_nav_days: number;
    amount_unit: "yuan";
    cash_residual_is_derived: boolean;
  };
};

/**
 * 查询资金流动（家庭级 / 账户级 / 组合级）。
 *
 * `ledger_id` 与 `portfolio_id` **二选一**（同传后端 400、都不传也 400）；
 * 家庭级没有 id 可推断，必须显式传 `scope: "family"`（与任何 id 互斥）。
 * 区间只影响逐笔 / 月度 / 曲线，累计指标恒为「自开户以来」。
 */
export function getCashFlow(params: {
  ledger_id?: number;
  portfolio_id?: number;
  scope?: "family";
  start_date?: string;
  end_date?: string;
}) {
  return http.request<ApiResponse<CashFlow>>("get", BASE_URL + "cash-flow/", {
    params
  });
}

/** 获取桑基图节点与链接数据 */
export function getSankeyData() {
  return http.request<ApiResponse<SankeyData>>("get", BASE_URL + "sankey/");
}

/** 分布分布聚合项：{name, value} */
export type DistributionItem = { name: string; value: number };

/**
 * 五笔钱单个档位。`key` / `label` **由后端枚举输出**，前端只展示不翻译
 * （`conventions.md` §2.9：配置标签文本的唯一真相源在后端）。
 */
export type AllocationBucket = { key: string; label: string; value: number };

/**
 * 五笔钱成员边界说明（#3031 / G4）。
 *
 * - `denominator`：分母 = 持仓 + 非负债成员资产行（房产 / 应收 / 负债都不进）；
 * - `excluded`：未纳入项（房产、应收…，以及**账外类现金**——流水推出的钱，没有资产行），
 *   **必须显式可见**——静默消失就是「少算 220 万」，或「44 万凭空不见」；
 * - `buckets`：全五档（含 0 值）。`allocation_distribution` 是图表契约，只列非零桶；
 *   卡片要回答「五笔钱各是多少」，空档本身是信息，故另开此键。
 *   恒等：`Σ buckets.value ≡ denominator ≡ Σ allocation_distribution.value`。
 */
export type AllocationScope = {
  denominator: number;
  excluded_total: number;
  excluded: DistributionItem[];
  liabilities_total: number;
  buckets?: AllocationBucket[];
};

/** 家庭级多维市值分布（后端唯一聚合出口，Overview/资产总览分布图表消费） */
export type DistributionsData = {
  type_distribution: DistributionItem[];
  allocation_distribution: DistributionItem[];
  market_distribution: DistributionItem[];
  account_distribution: DistributionItem[];
  category_distribution: DistributionItem[];
  liability_distribution: DistributionItem[];
  total_assets: number;
  total_liabilities: number;
  net_worth: number;
  positions_total_mv: number;
  allocation_scope?: AllocationScope;
};

/** 获取家庭级多维市值分布 */
/** 家庭级多维市值分布（`memberId`：按家庭成员切片，#1173） */
export function getDistributions(memberId?: number) {
  return http.request<ApiResponse<DistributionsData>>(
    "get",
    BASE_URL + "distributions/" + (memberId ? `?member_id=${memberId}` : "")
  );
}

/** 分组明细项（持仓或通用资产） */
export type GroupItem = {
  id: number;
  name: string;
  symbol?: string;
  asset_type?: string;
  type_label?: string;
  market?: string;
  market_label?: string;
  allocation?: string;
  allocation_label?: string;
  account_name?: string;
  quantity?: number;
  current_price?: number;
  market_value: number;
  pnl: number;
};

/** 维度分组（type/account/allocation），含 items 明细，后端聚合 */
export type PositionGroup = {
  name: string;
  total: number;
  total_pnl: number;
  count: number;
  items: GroupItem[];
};

export type GroupDimension = "type" | "account" | "allocation";

/** 获取持仓/资产按维度分组汇总（含 items 明细，后端唯一聚合出口） */
/** 持仓/资产分组明细（`memberId`：按家庭成员切片，#1173） */
export function getPositionGroups(
  dimension: GroupDimension,
  memberId?: number
) {
  return http.request<ApiResponse<PositionGroup[]>>(
    "get",
    BASE_URL + "groups/",
    {
      params: {
        dimension,
        ...(memberId ? { member_id: memberId } : {})
      }
    }
  );
}

/**
 * 资产快照单条（金额元；同比百分比后端计算，无历史为 null）
 *
 * #2132：快照记的是「**落库那一刻**的当前状态」，`snapshot_date` 只是标签——
 * 改持仓后历史不会更新，回填还会把今天的值贴到历史日期上。要「截至某日」的
 * 可回溯时点序列用 `getPnlCalendar`（后端 `pnl_snapshot_store`），两者不可混用。
 *
 * 本类型**只声明被消费的字段**：后端还返回 `realized_pnl` / `unrealized_pnl` /
 * `total_pnl` / `money_fund_income` 四列，但它们读的是流水 `realized_pnl` 列
 * （存量库全 0，与真零盈亏不可区分），与「已落袋表现」的 FIFO 自算口径不等价，
 * 故**刻意不声明、不消费**（见 docs/spec/tech-debt.md）。
 */
export type AssetSnapshotItem = {
  id: number;
  /** 账户ID；null=家庭级快照，非 null=该账户的账户级快照（#1181） */
  ledger_id: number | null;
  snapshot_date: string;
  total_assets: number;
  total_liabilities: number;
  net_worth: number;
  monthly_change_pct: number | null;
  yearly_change_pct: number | null;
};

/** 记录当日资产快照（幂等 upsert；可选 snapshot_date 回填，默认今天） */
export function postSnapshot(snapshot_date?: string) {
  return http.request<ApiResponse<AssetSnapshotItem>>(
    "post",
    BASE_URL + "snapshots/",
    {
      data: snapshot_date ? { snapshot_date } : {}
    }
  );
}

/**
 * 查询资产快照列表（升序，含同比；可选 start_date/end_date 闭区间）
 *
 * #1181 / D135：`ledger_id` / `portfolio_id` 互斥（同传后端 400）；都不传 = 家庭级。
 * 组合行只含持仓市值，且**历史从启用日起累积**（D62 禁止回填）——曲线短不是丢数据。
 */
export function getSnapshots(params?: {
  start_date?: string;
  end_date?: string;
  ledger_id?: number;
  portfolio_id?: number;
}) {
  return http.request<ApiResponse<AssetSnapshotItem[]>>(
    "get",
    BASE_URL + "snapshots/",
    {
      params
    }
  );
}

/**
 * #1812 收益日历单日状态（#1917 加 `partial`、#1942 拆「休市/没数据」，**缺数据绝不可画成 0**）
 *
 * - `updown`      有价且有持仓，当日盈亏非零
 * - `zero`        有价，当日盈亏恰为 0
 * - `partial`     **部分断档**（#1917 C 方案）：当天有标的有真报价、也有标的没有
 *   ⇒ **照常给出数值**，只是标注「数据不完整」。不可与 `closed` 合并——
 *   「有数据但不完整」与「无数据」对用户是完全不同的含义
 * - `no_price`    该标的整段无历史价格序列（`valuation_mode='balance'` 的银行理财/
 *   投顾/实物等，市值来自 `market_value_override` 单值非序列）
 * - `no_data`     **A 股开盘日**却一个可用价都取不到（净值未发布 / 每日同步任务没跑）。
 *   用户能处置（去跑同步），与「休市」不是一回事
 * - `no_position` 当天没有持仓（建仓前 / 清仓后）
 * - `closed`      **非 A 股开盘日**（周末 / 法定节假日 / 调休补班的周末）。
 *   判据是后端 `core/trading_calendar.is_trading_day()`，**不是**「当天有没有价格」
 *
 * #1942 之前 `no_data` 与 `closed` 共用一个状态码，UI 一律显示「休市」，
 * 于是「数据没同步」被读成「市场关门」。三方分工：
 * **有值但不全 → `partial`；一个值都没有 → 开盘日 `no_data` / 非开盘日 `closed`。**
 */
export type PnlCalendarState =
  | "updown"
  | "zero"
  | "partial"
  | "no_price"
  | "no_data"
  | "no_position"
  | "closed";

/** 收益日历单日 */
export type PnlCalendarDay = {
  date: string;
  /** 当日盈亏（元）；`null` = 不可算（无价格序列 / 休市 / 区间首日），**不是 0** */
  daily_pnl: number | null;
  /**
   * 当日净资产（元）；`null` = **有持仓但一笔都取不到价**（#2733 C）。
   * 与 0 不是一回事：0 表示当天没有持仓，`null` 表示「不知道」——
   * 绘图时必须断开（`connectNulls: false`），补 0 就是画一条假的地板线。
   */
  net_worth: number | null;
  /** 当日收益率（%）；分母为前一日净资产，`null` = 首日或分母为 0 */
  rate: number | null;
  state: PnlCalendarState;
  /**
   * 当日行按收盘估值预估（#2141 收盘估值定格回退；后端 `day_uses_estimate` 落点）。
   * 仅窗口内（今天往前 7 天）的行可能为 true，物化期间行永远没有——徽标据此展示，
   * 前端不按日期自行推断。
   */
  estimated?: boolean;
  /**
   * 估值口径的当日盈亏（元，#1752）：**有估值行就有**，官方净值到位后仍在——
   * 供「估值 vs 实际」对照。`daily_pnl` 是实际（官方优先），这两个数的差就是估值偏差。
   * 缺省（`undefined`）= 那天没有估值行；**不是 0**（前端不得补 0）。
   */
  estimated_pnl?: number;
};

/**
 * 收益序列粒度（#1925 日 / 月 / 年三视图）
 *
 * - `day`    逐日明细回 `days`
 * - `month`  按自然月聚合成 `periods`，**不回日明细**
 * - `year`   按自然年聚合成 `periods`，**不回日明细**
 *
 * 月 / 年不是另算的一条口径，而是同一条日序列的两种切法——聚合在后端做，
 * 前端只负责呈现，禁止二次盈亏计算。
 */
export type PnlCalendarGranularity = "day" | "month" | "year";

/**
 * 收益日历期间（月 / 年粒度）
 *
 * `period` 键格式：`YYYY-MM`（月）/ `YYYY`（年）。月键判定用**精确匹配
 * `YYYY-MM` 形状**，不是「键长即粒度」——#875 扩粒度后季键 `YYYY-Qn` 同为
 * 7 字符，靠长度会把季键误读成月键。柱状标签据此推导，不必另传展示字段。
 */
export type PnlCalendarPeriod = {
  period: string;
  /** 期间盈亏（元）；`null` = 该期间一天都算不出来（无价 / 休市），**不是 0** */
  pnl: number | null;
  /** 期间末净资产（元）；`null` = 该期末有持仓却取不到价（#2733 C，同 `PnlCalendarDay`） */
  net_worth: number | null;
  /** 期间收益率（%）；分母为**上一期间末**净资产，`null` = 无基线或基线为 0 */
  rate: number | null;
  state: PnlCalendarState;
};

/**
 * 收益日历序列（后端 as-of 派生，**前端不做二次盈亏计算**）
 *
 * 口径：`daily_pnl` = `total_pnl` 的日差分，**不是** `net_worth` 日环比。
 * 前者对存取款免疫（建仓瞬间未实现盈亏为 0，追加投入不改变盈亏总额）；
 * 后者会被资金流污染（存入 10 万当天凭空「赚」10 万）。展示时须写明这一点。
 */
export type PnlCalendarSeries = {
  ledger_id: number | null;
  scope: "family" | "ledger";
  /** 请求区间（月 / 年粒度下，后端为取首期间收益率基线多算的一天**不在**此列 */
  start_date: string;
  end_date: string;
  /**
   * 区间内日盈亏合计（元）。
   * 字段名 `month_total` 是 #1812 留下的历史名，语义一直是**区间合计**；
   * 月 / 年粒度下同样是该区间合计，不是「某一个月」。
   */
  month_total: number;
  /**
   * 区间收益率（%，#1942 ②）：「金额 / 收益率」切换后合计行显示的那个数。
   *
   * 分母是**区间前一天**净资产——与首个期间的 `rate` 同分母，而不是把日收益率相加
   * （那会算错复利）。`null` = 不可算：无基准（区间前一天取不到价）或区间内
   * 一个可算日都没有。**不可算不是 0%**，前端须显示占位而不是 0.00%。
   */
  range_rate: number | null;
  /** 本次请求的粒度（#1925）；不传时后端缺省回 `day` */
  granularity: PnlCalendarGranularity;
  /** 区间内是否存在可计价持仓（false = 整段无价格序列，前端应显示空态而非零收益） */
  has_any_price: boolean;
  /**
   * 覆盖率诊断 —— 前端据此区分两种「空」：
   * - `priced_positions === 0` 且 `latest_price_date` 为空 ⇒ **数据缺口**（该月没跑快照）
   * - `priced_positions === 0` 但有价格数据 ⇒ 持仓按日无估值序列（理财/实物等）
   * 混成一句话会把前者说成「你的持仓有问题」。
   */
  coverage: {
    total_positions: number;
    priced_positions: number;
    unpriced_positions: number;
  };
  /** 区间内可用的最新价格日（ISO）；空 = 该区间一条价格数据都没有 */
  latest_price_date: string | null;
  /**
   * 「投资以来」的起点（ISO，#1942）：最早一笔改变份额的流水的生效日。
   * 年视图据此取全区间（一格一年），**不再由前端写死年数窗口**；
   * 无持仓 / 无流水时为 `null`，前端回落到「今年」。
   */
  first_txn_date: string | null;
  /** 逐日明细；`month` / `year` 粒度恒为空数组（聚合下推，不回日明细） */
  days: PnlCalendarDay[];
  /** 期间聚合；`day` 粒度恒为空数组 */
  periods: PnlCalendarPeriod[];
};

/**
 * 查询收益日历（#1812 / #1925）
 *
 * 与 `getSnapshots` 的区别：快照表记的是「落库当日那一刻的当前状态」，
 * 改持仓后历史**不会**更新，回填还会把今天的值贴到历史日期上；
 * 本接口从流水 + 历史价格现算，改持仓后历史自动跟着变。
 *
 * 传 `ledger_id` 返回该账户级序列；不传返回家庭级。
 * 传 `granularity` 决定回 `days` 还是 `periods`（见 `PnlCalendarGranularity`）。
 */
export function getPnlCalendar(params?: {
  start_date?: string;
  end_date?: string;
  ledger_id?: number;
  /** 组合档（D135）；与 `ledger_id` 互斥。组合档不读物化行，整段现算 */
  portfolio_id?: number;
  granularity?: PnlCalendarGranularity;
}) {
  return http.request<ApiResponse<PnlCalendarSeries>>(
    "get",
    BASE_URL + "pnl-calendar/",
    {
      params
    }
  );
}

/** #2134 基准超额收益结果：区间收益 vs 基准指数同期涨跌幅（缺数据一侧为 null，不造 0） */
export type BenchmarkExcessResult = {
  scope: "family" | "ledger" | "portfolio";
  ledger_id: number | null;
  portfolio_id: number | null;
  start_date: string;
  end_date: string;
  /** scope 区间收益率（%）；为 null 的原因见 range_reason */
  range_rate: number | null;
  /** 区间盈亏（元） */
  range_pnl: number | null;
  /**
   * range_rate 的分母（区间前一天净资产，元）——仅服务端组合级聚合使用；
   * 前端**禁止**拿它二次计算收益率（口径唯一，见 AGENTS.md）。
   */
  range_baseline: number | null;
  /**
   * null=正常；否则 range_rate 为 null 的原因
   * （no_position / no_members / baseline_missing / baseline_not_representative…）。
   * `baseline_not_representative`：区间起点净资产被入金稀释到极小，简单区间收益率
   * 会被放大到无意义量级，后端降级不报数（也不给超额与曲线）。
   */
  range_reason: string | null;
  benchmark: {
    code: string | null;
    name: string | null;
    /** 指数区间涨跌幅（%） */
    range_return: number | null;
    /** 指数实际取数首 / 末交易日（ISO），供复核「同期」是否对齐 */
    bench_start_date: string | null;
    bench_end_date: string | null;
    /** null=正常；否则降级原因（non_cn_a_holdings / unrecognized_benchmark / index_insufficient_data…） */
    reason: string | null;
  } | null;
  /** 超额（百分点）= range_rate − benchmark.range_return；任一侧为 null 则为 null */
  excess_return: number | null;
  /**
   * 逐日累计曲线（#2685）：`scope_cum_pct` 分母固定为区间前一日净资产，
   * 故**末点 ≡ range_rate**；`benchmark_cum_pct` 末点 ≡ benchmark.range_return，
   * 基准不可算时全程 null（前端只画组合线，不画 0 线冒充基准）。
   * 某日无报价 ⇒ 该字段 null，前端断线，不用前值伪装成走平。
   */
  series: Array<{
    date: string;
    scope_cum_pct: number | null;
    benchmark_cum_pct: number | null;
  }>;
};

/** 可选基准（#2685）：唯一出口 = 后端 BENCHMARK_INDICES，前端不再硬编码 */
export type BenchmarkOption = {
  /** 指数代码（如 `000300.SH`）；写入 `Portfolio.benchmark` 用这个 */
  code: string;
  name: string;
};

/** 查询可选基准清单（顺序由后端常量声明顺序决定，前端不二次排序） */
export function getBenchmarks() {
  return http.request<ApiResponse<BenchmarkOption[]>>(
    "get",
    BASE_URL + "benchmarks/"
  );
}

/** 收益归因的品种行（#2135）：区间盈亏 + 占比 */
export type PnlAttributionRow = {
  position_id: number;
  symbol: string;
  name: string | null;
  asset_type: string | null;
  ledger_id: number | null;
  /** 区间盈亏（元，已含已实现） */
  pnl: number;
  /**
   * 占 **|区间合计|** 的百分比（= pnl ÷ |total_pnl| × 100）。
   *
   * 分母取绝对值，**符号恒随 `pnl`**：亏损区间里盈利行是正号、亏损行是负号，
   * 不会出现「+¥104.68 −1.32%」这种金额与占比反号的读法（占比反号曾被误读成
   * 「这笔是亏的」）。因此 `pct × |total_pnl|` = 该行 `pnl`。
   * 合计为 0（没赚没赔）时为 null（不是 0%）。
   */
  pct: number | null;
};

/** 收益归因的大类聚合行（#2135）：按 asset_type 分桶 */
export type PnlAttributionCategory = {
  asset_type: string;
  pnl: number;
  positions_count: number;
  /** 与 `PnlAttributionRow.pct` 同口径（分母取 |合计|，符号随 pnl） */
  pct: number | null;
};

/** 无价降级行（#2135）：持有但整窗无价格数据，不进合计 */
export type PnlAttributionUnpricedRow = Omit<PnlAttributionRow, "pnl" | "pct">;

export type PnlAttributionPayload = {
  scope: "family" | "ledger" | "portfolio";
  ledger_id: number | null;
  portfolio_id: number | null;
  start_date: string;
  end_date: string;
  /** 「投资以来」起点（作用域内最早一笔资金流水）；无流水为 null */
  first_txn_date: string | null;
  /**
   * 区间合计盈亏（元）；整窗无可算日时为 null——诚实降级，不是 0
   *（0 会被读成「没赚没赔」，而真相是「算不了」）。
   * Σ positions[].pnl ≡ 同窗 pnl-calendar 的 month_total（构造保证）。
   */
  total_pnl: number | null;
  has_any_computable: boolean;
  /** 逐品种贡献，按 |pnl| 降序 */
  positions: PnlAttributionRow[];
  /** 大类贡献，按 |pnl| 降序 */
  categories: PnlAttributionCategory[];
  /** 持有但整窗无价的持仓——不进合计，前端折叠提示 */
  unpriced_positions: PnlAttributionUnpricedRow[];
};

/**
 * 查询区间收益 vs 基准指数超额收益（#2134 账本对齐-D）
 *
 * `start_date` / `end_date`（YYYY-MM-DD）必填；`ledger_id` 与 `portfolio_id`
 * 互斥。基准缺失（港美股持仓 / 未识别基准 / 指数数据不足）一律诚实降级 null，
 * 前端显示「--」，不显示 0。
 */
export function getBenchmarkExcess(params: {
  start_date: string;
  end_date: string;
  ledger_id?: number;
  portfolio_id?: number;
}) {
  return http.request<ApiResponse<BenchmarkExcessResult>>(
    "get",
    BASE_URL + "benchmark-excess/",
    {
      params
    }
  );
}

/**
 * 查询区间收益归因（#2135）
 *
 * 复用 pnl 引擎唯一盈亏口径（同一次 _compute_days 遍历、同一条基准推进），
 * Σ positions[].pnl 与同窗 pnl-calendar 的 month_total 由构造保证一致。
 * `ledger_id` 与 `portfolio_id` 互斥；不传两者 = 家庭级。
 */
export function getPnlAttribution(params?: {
  start_date?: string;
  end_date?: string;
  ledger_id?: number;
  portfolio_id?: number;
}) {
  return http.request<ApiResponse<PnlAttributionPayload>>(
    "get",
    BASE_URL + "pnl-attribution/",
    {
      params
    }
  );
}

/** 跨账本疑似重复组（幽灵重复扫描结果）：同一笔交易疑似出现在多个账本 */
export type GhostDuplicateGroup = {
  symbol: string;
  confirm_date: string | null;
  txn_type: string;
  amount_yuan: number;
  ledger_ids: number[];
  ledger_names: string[];
  count: number;
};

/** family 级幽灵重复扫描（#1066 / #1020）：非阻断软提示，供总览页横幅指名来源账本 */
export function getGhostDuplicates() {
  return http.request<ApiResponse<GhostDuplicateGroup[]>>(
    "get",
    BASE_URL + "ghost-duplicates/"
  );
}

/* ──────────────────────────────持仓穿透（#870 B2）──────────────────────────────
 * 后端 services/penetration.py 的出参**逐字段照抄**，不在前端二次推导比率：
 * 后端已按「已穿透 / 未穿透」两栏算好，并把「现金等价物（本质无股票敞口）」与
 * 三个真缺口分开标了 reason。**禁止在前端把 penetrated_ratio 与
 * other_schemes 的比率并列或相加**——两套分类体系不可相加（GICS 只标注港股）。
 */

/** 未穿透原因（后端 REASON_* 的字面量；reason_label 是其中文说明） */
export type PenetrationReason =
  | "cash_equivalent"
  | "fund_alloc_missing"
  | "etf_holding_missing"
  | "industry_map_missing";

/** 行业层一项（csrc / gics 主口径） */
export type PenetrationIndustry = {
  code: string;
  name: string;
  value_cny: number;
  ratio_of_total: number;
  ratio_of_penetrated: number;
  fund_count: number;
};

/** 非主口径体系（如 csrc 页面上的 gics）：带自身覆盖率，禁止与主口径并列 */
export type PenetrationOtherScheme = {
  label: string;
  covered_cny: number;
  /** 该体系只覆盖参与基金市值的多少（实测 gics 仅个位数） */
  covered_ratio_of_fund: number;
  industry_total_cny: number;
  industry_ratio_of_covered: number;
  note: string;
  industries: PenetrationIndustry[];
  /** 直持腿在该体系下的行业分布（#1981）；与 `industries`（基金部分）互补不重叠 */
  direct_industries: Array<{
    code: string;
    name: string;
    value_cny: number;
    ratio_of_total: number;
  }>;
};

/** 个股层一项（code 为 __other__ 时name 为「其他」，是截断的聚合行） */
export type PenetrationStock = {
  code: string;
  name: string;
  value_cny: number;
  ratio_of_total: number;
  holder_fund_count: number;
};

/** 未穿透的一腿（逐条带 reason，真缺口与本质无敞口可区分） */
export type PenetrationUnpenetrated = {
  symbol: string;
  name: string;
  asset_type: string;
  value_cny: number;
  ratio_of_total: number;
  reason: PenetrationReason;
  reason_label: string;
};

export type PenetrationCoverage = {
  penetrated_cny: number;
  unpenetrated_cny: number;
  penetrated_ratio: number;
  fund_cny: number;
  direct_cny: number;
  cash_equivalent_cny: number;
  unpenetrated_fund_cny: number;
};

/**
 * #2617 持仓结构口径（穿透面板「持仓结构」档，2026-10-30 由「直接持有」改名）。
 *
 * 与 `PenetrationData.industries`（穿透持仓）共用同一批持仓：本结构里基金整块
 * 不拆底层，`industries` 只含直持腿。各项合计 = `total_cny`。
 */
export type PenetrationDirectView = {
  industries: Array<{
    code: string;
    name: string;
    value_cny: number;
    ratio_of_total: number | null;
  }>;
  /** 基金整块市值（不拆底层） */
  fund_cny: number;
  /** 基金整块占持仓总市值（0–1，与 industries[].ratio_of_total 同量纲） */
  fund_ratio: number;
  /** 命中「个股→行业」映射的直持金额（等于 industries 各项之和，单列便于算缺口） */
  mapped_cny: number;
  mapped_ratio: number;
  /** 无行业映射的直持腿（环形图里单列「未映射直持」扇区，不凭空补 0 值行业）；**不含现金等价物** */
  unmapped_cny: number;
  unmapped_ratio: number;
  /** 现金等价物（货基/逆回购）单列：本质无股票敞口，不是映射缺口 */
  cash_equivalent_cny: number;
  cash_equivalent_ratio: number;
  /** 当前口径下是否至少有一条直持映射；false 时直持图必然为空（映射数据源缺口，非缺陷） */
  mapping_available: boolean;
  /** 未映射成因说明；无缺口时为 null。界面须原样展示，不得自行改写 */
  unmapped_reason: string | null;
  total_cny: number;
  note: string;
};

export type PenetrationData = {
  as_of: string;
  scheme: string;
  scheme_label: string;
  /** #2595 三级口径标记：family / ledger / portfolio（与归因、超额同枚举） */
  scope: "family" | "ledger" | "portfolio";
  ledger_id: number | null;
  portfolio_id: number | null;
  total_value_cny: number;
  coverage: PenetrationCoverage;
  industries: PenetrationIndustry[];
  /** #2617 持仓结构口径（图 A）：基金整块不拆底层，用于与穿透持仓对照 */
  direct_view: PenetrationDirectView;
  /** 行业合计不足 100% 的差额＝该基金的债券/现金/其他，**不是缺失数据** */
  industry_non_equity_cny: number;
  other_schemes: Record<string, PenetrationOtherScheme>;
  stocks: PenetrationStock[];
  stocks_coverage: {
    covered_cny: number;
    fund_count_by_basis: Record<string, number>;
    report_period_by_basis: Record<string, string>;
  };
  unpenetrated: PenetrationUnpenetrated[];
  report_periods: Record<string, number>;
  /** 后端写死的口径说明，界面须原样展示而非自行改写 */
  notes: string[];
};

/**
 * 获取持仓穿透聚合（#870；#2595 三级口径）。
 * @param scheme 主口径分类体系，默认 csrc（实测只有 2 只基金缺 csrc，口径最全）
 * @param scope 账户级 / 组合级：`ledger_id` 与 `portfolio_id` 互斥（后端 400）；
 *   均不传 = 家庭级。组合级语义同归因（#2135）：显式归属 + 成员账本继承。
 */
export function getPenetration(
  scheme: "csrc" | "gics" = "csrc",
  scope?: { ledger_id?: number; portfolio_id?: number }
) {
  return http.request<ApiResponse<PenetrationData>>(
    "get",
    BASE_URL + "penetration/",
    { params: { scheme, ...(scope ?? {}) } }
  );
}

/**
 * #2617 持仓结构：资产类别占比 + 股基分列 Top N + 集中度。
 *
 * 股票与基金**分开排名**（份额与价格不可比）；同一标的跨账户已由后端合并，
 * `accounts` 是合并了几个账户。前端不再二次计算占比与排名（D5 唯一出口）。
 */
export type PositionStructureItem = {
  symbol: string | null;
  name: string | null;
  asset_type: string | null;
  value_cny: number;
  ratio_of_total: number | null;
  ratio_of_group: number | null;
  accounts: number;
};

export type PositionStructureGroup = {
  label: string;
  count: number;
  total_cny: number;
  ratio_of_total: number | null;
  top: PositionStructureItem[];
  top5_ratio_of_group: number | null;
  top5_ratio_of_total: number | null;
};

export type PositionStructureData = {
  scope: "family" | "ledger" | "portfolio";
  ledger_id: number | null;
  portfolio_id: number | null;
  total_cny: number;
  position_count: number;
  /**
   * 账户级固定视角（#2739）：`stock` / `fund` / `null`。
   *
   * `null` = 组合级或家庭级 ⇒ 前端**保留**股基切换控件（跨类型账户混合，
   * 切换才有意义）。非 null = 账户级 ⇒ 视角由账户类型决定，**不提供切换**。
   */
  view: "stock" | "fund" | null;
  /** 账户的内部资产类口径键（stock/fund/bank/property/e_account），非账户级为 null */
  ledger_type: string | null;
  /** 走类现金口径的市值（账户级下排除出持仓榜的货基等）；非账户级恒为 0 */
  cash_like_cny: number;
  by_asset_class: Array<{
    key: string;
    label: string;
    value_cny: number;
    ratio_of_total: number | null;
  }>;
  groups: Record<"stock" | "fund", PositionStructureGroup>;
  concentration: {
    top5_ratio_of_total: number | null;
    top5_ratio_of_stock: number | null;
    top5_ratio_of_fund: number | null;
  };
  notes: string[];
};

/**
 * 获取持仓结构（#2617）。
 * @param scope `ledger_id` / `portfolio_id` 互斥（后端 400），均不传 = 家庭级
 * @param topN 每组榜单条数，默认 5（后端夹取 1–50）
 */
export function getPositionStructure(
  scope?: { ledger_id?: number; portfolio_id?: number },
  topN = 5
) {
  return http.request<ApiResponse<PositionStructureData>>(
    "get",
    BASE_URL + "position-structure/",
    { params: { top_n: topN, ...(scope ?? {}) } }
  );
}

/**
 * 场外基金收盘估值定格行（#2141 落库 / #2142 对照三列）。
 *
 * - `status`: `estimated`（预估定格）| `confirmed`（官方净值已对照确认，#2142）；
 * - `official_nav` / `deviation` / `deviation_pct`: 对照三列，confirmed 行有值、
 *   estimated 行为 null（**不是 0**）——徽标/提示按 null 容错，不显示脏值；
 * - `source_time` 为源端字符串原样（如 "2026-10-13 15:00"），前端不解析。
 */
export type FundValuationRow = {
  fund_code: string;
  estimated_nav: number | null;
  change_pct: number | null;
  source: string | null;
  source_time: string | null;
  status: string | null;
  official_nav?: number | null;
  deviation?: number | null;
  deviation_pct?: number | null;
};

/** 某日收盘估值定格清单（需登录；date 缺省为上海时区今日） */
export function getFundValuation(params?: {
  date?: string;
  fund_code?: string;
}) {
  return http.request<ApiResponse<FundValuationRow[]>>(
    "get",
    BASE_URL + "fund-valuation/",
    { params }
  );
}

/* ───────────────────────首页「最新收益」卡（当日盈亏）─────────────────────────
 * 后端唯一出口 `services/pnl/today_pnl.py`：与收益日历**同一次遍历、同一条盈亏口径**
 * （`Σ classes[].pnl ≡ 日历当日格`）。前端禁止按持仓自己再算一遍——
 * 两套算法必然分叉，第一个坏结果是「首页 +1,227.88 / 日历 +1,198.20」。
 *
 * 状态契约（用户 2026-11-03 拍板）：
 *   estimated  当日价含基金收盘估值定格 ⇒ 徽标「估」，官方净值到位后自动翻 confirmed
 *   confirmed  该大类当日全部持仓都有官方当日价
 *   partial    部分标的本日还没出价（盘中 / 同步没跑）：金额只算了已出价的
 *   empty      该大类当日无持仓
 *   no_data    整卡算不出（无持仓 / 全部持仓无价格序列）——此时 `total_pnl` 为 null
 */

export type TodayPnlStatus =
  "estimated" | "confirmed" | "partial" | "empty" | "no_data";

/** 当日估值的分组维度（D92）：一份当日收益，三种切法 */
export type TodayPnlDimension = "class" | "ledger" | "portfolio";

/**
 * `GET /summary/today-pnl/` 的通用查询参数（单资源 + 两个正交参数）。
 *
 * - `dimension` 决定 `groups[]` 怎么分组，默认 `class`（首页股票 / 基金）；
 * - `ledger_id` / `portfolio_id` 决定作用域，**互斥**（同时传后端 400）；
 *   均不传 = 家庭级。`scope` 由这两个 id 推导后回带，不作为入参。
 */
export type TodayPnlQuery = {
  dimension?: TodayPnlDimension;
  ledger_id?: number;
  portfolio_id?: number;
};

/** 一行分组（品类 / 账户 / 组合），与 `total_pnl` 由后端构造保证可加总 */
export type TodayPnlGroup = {
  /** 品类维度为 `stock` / `fund`；账户 / 组合维度为对应 id 的字符串 */
  key: string;
  label: string;
  /** 当日盈亏（元）；null = 该桶今天没有真报价 ⇒ 显示「—」，不是 0 */
  pnl: number | null;
  rate: number | null;
  /** 当前市值（元），与账户页同源 */
  market_value: number;
  status: TodayPnlStatus;
};

/**
 * 分项大类（卡面只出「股票 / 基金」：只有这两类有统一的当日估值口径）。
 *
 * 2026-11-04（D77）起 `stock` 覆盖股票 / ETF / 可转债（`asset_class` 按定价方式分桶）；
 * 2026-11-06（D91）起用户可见标签统一为「股票 / 基金」，集合边界由前端小字说明。
 * 标签由后端 `CLASS_LABELS` 下发——前端不要按 asset_type 自己判类。
 */
export type TodayPnlClass = {
  key: "stock" | "fund";
  label: string;
  /** 当日盈亏（元）；null = 该大类今天一个真报价都没有（前值回填的 0 不是收益） */
  pnl: number | null;
  /** 当日收益率（%）；分母 = 前一基准日该大类市值，null = 分母缺失 */
  rate: number | null;
  market_value: number;
  /**
   * 该大类占「投资类资产」的比例（%，后端 `summary_service.ratio_pct` 统一舍入）。
   *
   * 前端**不做**这道除法：占比与卡面上的两个金额必须是同一次计算的两个切面，
   * 各算一遍就会出现「金额能对上、百分比差 0.1」的观感 bug。盘中的价格替换
   * 由 `todayPnlOverlay` 用同一规则重算（见其 `ratioPct`）。
   * null = 投资类资产为 0（无股票无基金），此时不显示该项。
   */
  share_of_invested: number | null;
  status: TodayPnlStatus;
};

/**
 * 盘中价格替换的输入（**只换价、不重算盈亏**）。
 *
 * `price` 是后端当日取价（元，已折 CNY），`quantity` 是份额（份）。
 * 前端拿到实时价后只做 `(实时价 − price) × quantity` 的增量，加到后端分项上——
 * 这样盘中跳动的数在收盘那一刻**必然收敛回后端值**，不会出现两套算法各差几块钱。
 */
export type TodayPnlHolding = {
  symbol: string;
  class: "stock" | "fund";
  quantity: number;
  price: number;
};

export type TodayPnlData = {
  /** 该收益所属日；`is_today=false` 表示今天还没有当日报价（盘中 / 净值未出） */
  date: string;
  is_today: boolean;
  /** 收益日历的状态码（updown / zero / partial …），口径同 `PnlCalendarState` */
  state: string;
  status: TodayPnlStatus;
  /** 当日盈亏（元）= Σ classes[].pnl；null = 算不出（不是 0） */
  total_pnl: number | null;
  /** 当日收益率（%）；null = 分母缺失 */
  total_rate: number | null;
  /** 投资类资产市值（元）= 股票 + 基金；null = 无持仓 */
  invested_value: number | null;
  /**
   * 投资类资产占**家庭总资产**的比例（%，后端直出）。
   *
   * 它回答的是卡面最容易断掉的那个问题：411,679 在 3,395,884 里算什么。
   * 分母是 `/api/summary/` 的总资产（同一个 `family_totals`），前端不自己除——
   * 否则卡面「总资产」与这个占比可能来自两次聚合，口径对不上。
   * null = 家庭总资产为 0 或未加载到（**不是 0%**，见后端 `ratio_pct`）。
   */
  invested_ratio_of_assets: number | null;
  /** 「其他」类市值（债券 / 货基 / 理财 / 实物等，无当日估值口径，卡面不列，仅供口径说明） */
  other_value: number | null;
  /**
   * 无当日报价、但市值已按账户页同一口径计入的持仓（笔数 / 元）。
   * 这些标的的当日收益是 null，不能当成「没赚没亏」；卡面副标题据此标注，
   * 避免用户以为市值漏了一块。后端必出，可选类型仅为兼容旧缓存与测试桩。
   */
  unvalued_count?: number;
  unvalued_value?: number | null;
  /**
   * 作用域 / 维度（D92 通用化）：单资源的两个正交切面。
   * `scope` 由 `ledger_id` / `portfolio_id` 推导后回带，前端别按 id 自己判。
   */
  scope: "family" | "ledger" | "portfolio";
  dimension: TodayPnlDimension;
  ledger_id: number | null;
  portfolio_id: number | null;
  /**
   * true = `total_pnl` 与 `groups` 只含已归属组合的持仓。
   * 用户拍板：不单列未归属桶，只在这里标一句「不含未归属持仓」。
   */
  excludes_unassigned: boolean;
  /** 按 `dimension` 分组；`Σ groups[].pnl ≡ total_pnl` 由后端构造保证 */
  groups: TodayPnlGroup[];
  classes: TodayPnlClass[];
  holdings: TodayPnlHolding[];
};

/**
 * 当日估值（单资源，D92）：首页 / 账户 / 组合 / 品类共用这一个端点。
 *
 * - 不传参 = 首页：股票 / 基金分项，与收益日历当日格同源；
 * - `dimension=ledger` / `portfolio`：列表页**一次批量取数**，按 `groups[].key`
 *   （id 字符串）映射，不要一张卡片发一个请求；
 * - `ledger_id` / `portfolio_id` 互斥（后端 400），均不传 = 家庭级；
 * - `excludes_unassigned` 为 true 时须标「不含未归属持仓」；
 * - `groups[].pnl === null` 是「没数」，显示 `—`，绝不补 0。
 */
export function getTodayPnl(params?: TodayPnlQuery) {
  return http.request<ApiResponse<TodayPnlData>>(
    "get",
    BASE_URL + "today-pnl/",
    { params }
  );
}

/**
 * 一笔逆回购买入合约（后端 `lots`，仅逆回购下发）。
 *
 * 同一标的不同日期的买入是**两笔独立合约**、分别到期（真库 SH204001 两笔）。
 * 回款弹窗按它逐笔选择：`outstanding_amount` 才是这一笔还剩多少没回。
 * `date` 取交易日、缺失时用确认日兜底，两者都无则是 null（展示「日期缺失」，不猜）。
 */
export type CashLikeLot = {
  /** 买入流水 id：回款时原样回传 `transaction_id` */
  id: number;
  /** 回购日期（`YYYY-MM-DD`），缺失为 null */
  date: string | null;
  /** 该笔买入本金（元，不含手续费） */
  amount: number;
  /** 该笔尚未回款的在途本金（元） */
  outstanding_amount: number;
};

/**
 * 账外类现金逐产品明细（持仓页「类现金」分组）。
 *
 * 货基 / 逆回购按**流水净额**记账（`position_id IS NULL`，不建持仓行），
 * 所以不会出现在持仓明细表里，但它们在**总资产里已经算过**。
 *
 * ⚠️ 这只是展示：**禁止**把这里的金额再加进页面任何合计，否则双计。
 */
export type CashLikeItem = {
  ledger_id: number | null;
  ledger_name: string;
  name: string;
  symbol: string | null;
  asset_type: string;
  asset_type_label: string;
  /** 在途本金净额（元）：买入 − 已回款，不含收益；不是投入成本 */
  net_amount: number;
  /** 累计收益（元） */
  income_amount: number;
  /** 在途本金 + 收益（元） */
  total_amount: number;
  txn_count: number;
  /** 逐笔买入合约（仅逆回购），回款弹窗据此按笔结清 */
  lots?: CashLikeLot[];
};

export type CashLikeBreakdown = {
  items: CashLikeItem[];
  total_net_amount: number;
  total_income_amount: number;
  total_amount: number;
};

/** 家庭级账外类现金明细（跨账户，按「账户 + 产品」归组） */
export function getCashLikeBreakdown() {
  return http.request<ApiResponse<CashLikeBreakdown>>(
    "get",
    BASE_URL + "cash-like/"
  );
}

/** 单笔账外类现金流水（#4261 逐笔管理） */
export type CashLikeFlow = {
  id: number;
  ledger_id: number | null;
  ledger_name: string;
  asset_type: string;
  txn_type: string;
  amount: number;
  position_name: string;
  symbol: string;
  trade_date: string | null;
  confirm_date: string | null;
  notes: string;
  is_income: boolean;
  covered: boolean;
  covered_position_id: number | null;
  is_manual: boolean;
  bucket: string | null;
};

export type CashLikeFlowList = {
  items: CashLikeFlow[];
  total: number;
  page: number;
  per_page: number;
  has_more: boolean;
};

export type CashLikeFlowQuery = {
  ledger_id?: number;
  asset_type?: string;
  q?: string;
  include_covered?: boolean;
  page?: number;
  per_page?: number;
};

export type CashLikeFlowCreateInput = {
  ledger_id: number;
  asset_type: string;
  kind: string;
  position_name: string;
  symbol?: string;
  amount: number;
  confirm_date: string;
  trade_date?: string;
  notes?: string;
  client_token?: string;
};

export type CashLikeFlowUpdateInput = {
  amount?: number;
  confirm_date?: string;
  trade_date?: string;
  position_name?: string;
  symbol?: string;
  txn_type?: string;
  notes?: string;
};

/** 账外类现金流水列表（#4261；默认只列未归置） */
export function listCashLikeFlows(params: CashLikeFlowQuery) {
  return http.request<ApiResponse<CashLikeFlowList>>(
    "get",
    BASE_URL + "cash-like/flows/",
    { params }
  );
}

/** 补录一笔账外类现金流水（#4261） */
export function createCashLikeFlow(payload: CashLikeFlowCreateInput) {
  return http.request<
    ApiResponse<{
      ids: number[];
      created: number;
      reused: number;
      kind: string;
    }>
  >("post", BASE_URL + "cash-like/flows/", { data: payload });
}

/** 单笔编辑账外类现金流水（#4261） */
export function updateCashLikeFlow(
  id: number,
  payload: CashLikeFlowUpdateInput
) {
  return http.request<ApiResponse<CashLikeFlow>>(
    "patch",
    `${BASE_URL}cash-like/flows/${id}/`,
    { data: payload }
  );
}

/** 单笔删除未归置的账外类现金流水（#4261） */
export function deleteCashLikeFlow(id: number) {
  return http.request<ApiResponse<null>>(
    "delete",
    `${BASE_URL}cash-like/flows/${id}/`
  );
}

/* ───────────────────────清仓周期统计（#2131 · 账本对齐 A'）───────────────────────
 * 后端 services/analytics/cleared_cycles.py 的出参逐字段照抄，前端不做二次计算：
 * 盈亏由后端 FIFO 配对自算并**扣买卖双边手续费**（买入费按份额摊入配对成本，
 * D191），不读流水 realized_pnl 列——存量库该列全 0；
 * 周期 = 首买 → 份额归零；数据末尾仍持有的标的未完结、不产出。
 *
 * ⚠️ `realized_pnl` / `pnl_pct` / `avg_holding_days` 为 **null = 不可算**
 * （部分配对：先卖后买 / 无买入流水），**不是 0**——展示占位「--」，
 * 且该周期不进汇总的胜率/盈亏比样本（pnl_known=false）。
 */

/** 清仓后涨跌幅的四种状态（#2773）：互斥且穷尽，`post_clear_pct` 只有 `ok` 时非空 */
export type PostClearStatus =
  "ok" | "no_nav_at_sell" | "no_nav_after" | "not_supported";

/**
 * 轮内单笔——「这一轮怎么赚的」的最小粒度。
 *
 * `op` 由后端判定，前端**不再自己按买卖推**：
 * - 买入：轮内第 1 笔 = 建仓，之后 = 加仓；
 * - 卖出：份额归零 = 清仓（`is_final`），否则 = 减仓。
 *
 * 恒等式：非部分配对周期里 `sum(legs.realized_pnl) === cycle.realized_pnl`。
 * `realized_pnl` 为 null = 这一笔部分配对（先卖后买 / 缺买入流水），**不是 0**。
 */
export type ClearedCycleLeg = {
  /** 流水 id；null = 老数据缺 id（点不进流水，入口置灰） */
  txn_id: number | null;
  date: string | null;
  txn_type: "buy" | "sell";
  op: "建仓" | "加仓" | "减仓" | "清仓";
  /** 品类快照：决定价格小数位（基金 4 位 / 股票 2 位），不从代码形态猜 */
  asset_type?: string | null;
  /** 份额（份，已从 0.0001 份换算） */
  shares: number;
  /** 成交单价（元/份）；null = 无价也无金额可反算 */
  price: number | null;
  /** 成交金额（元） */
  amount: number;
  /** 手续费（元）；0 = 无费用记录，不是「未知」 */
  fee: number;
  /** 这一笔配对的买入成本（元，含按份额摊入的买入费）；仅卖出且全额配对时有值 */
  matched_cost: number | null;
  /** 这一笔的已实现盈亏（元，已扣本笔卖出费）；买入笔恒为 null */
  realized_pnl: number | null;
  /** 这一笔的收益率（%）= 盈亏 / 本笔配对成本（含买入费）；买入笔恒为 null */
  pnl_pct: number | null;
  /** 是否使份额归零（卖出笔专用；买入笔恒 false） */
  is_final: boolean;
};

/** 单个清仓周期（首买 → 末卖；金额单位元，日期 ISO） */
export type ClearedCycle = {
  symbol: string;
  /** 归一身份键（#2774）：产品数按它去重，写法变体（HK00700 / 00700.HK）算同一只 */
  identity?: string;
  name: string | null;
  /** 该标的第几次清仓（同一标的可有多轮周期） */
  cycle_number: number;
  first_buy_date: string | null;
  last_sell_date: string | null;
  buy_count: number;
  sell_count: number;
  trade_count: number;
  total_buy_amount: number;
  total_sell_amount: number;
  /** 周期已实现盈亏（元）；null = 部分配对不可算，非 0 */
  realized_pnl: number | null;
  /** 收益率（%）= 盈亏 / **本轮峰值净投入本金**（不是配对成本、也不是全部买入额）；null = 不可算 */
  pnl_pct: number | null;
  /** 份额加权平均持有天数；null = 无有效配对 */
  avg_holding_days: number | null;
  /**
   * 周期涉及的账户名（去重、按账户 id 升序）。**空数组 = 流水没有 ledger_id**
   * （存量迁移 / 未归档持仓），不是「查不到」——表格显示 `--`。
   *
   * 周期不按账户拆分：同一只产品在多个账户买入仍是一轮，这里给出全部账户，
   * 表格只展示首个 + 其余数量（悬浮看全）。
   */
  ledger_names: string[];
  /** 周期内现金分红合计（元）；无分红为 null，不进盈亏样本 */
  dividend_total: number | null;
  /** false = 部分配对，不进汇总胜率/盈亏比样本 */
  pnl_known: boolean;
  caveats: string[];
  /**
   * 清仓后涨跌幅（%）（#2773）——**仅在传 `include_post_clear` 时下发**。
   * null = 算不出（看 `post_clear_status` 是哪一种「算不出」），**不是 0**：
   * 0 的含义是「卖掉之后不涨不跌」，与「没有净值可算」必须分开。
   */
  post_clear_pct?: number | null;
  /** 状态码；不传 include_post_clear 时字段不存在 */
  post_clear_status?: PostClearStatus;
  /**
   * 最新净值日（YYYY-MM-DD），仅 `ok` 时有值。**必须与涨跌幅一起展示**——
   * 不标「截至哪天」，一个停在几个月前的数会被当实时值读。
   */
  post_clear_as_of?: string | null;
  /** 实际使用的价格口径：场外 acc_nav（含分红再投）/ unit_nav（不含）；场内 adj_close（前复权） */
  post_clear_basis?: "acc_nav" | "unit_nav" | "adj_close" | null;
  /**
   * 进行中的轮次：`true` 表示这一轮**没卖完**，`last_sell_date` 为 null。
   *
   * 此时 `realized_pnl` 是「**已落袋的那部分**」，不是整轮收益——整轮要等清仓才算
   * 得出来。界面文案必须跟着改（「已实现」而非「本轮盈亏」），否则用户会把它当成
   * 这一轮的最终成绩。
   */
  is_open?: boolean;
  /** 剩余未卖份额（份）；仅 `is_open` 时有值 */
  open_shares?: number;
  /** 轮内逐笔；**仅在传 `include_legs` 时下发**（默认不带，响应体积差一个量级） */
  legs?: ClearedCycleLeg[];
};

/** 跨周期汇总（样本仅含 pnl_known 周期；零盈亏计样本不计胜负） */
export type ClearedCyclesSummary = {
  cycle_count: number;
  /**
   * 清仓产品数（#2774）：按归一身份键去重，与 `cycle_count`（清仓次数）含义不同——
   * 同一只标的可能被清仓多轮（`cycle_number`），「清过 3 轮」≠「清过 3 只」。
   */
  product_count: number;
  sample_count: number;
  win_count: number;
  loss_count: number;
  /** 胜率（%）；无样本为 null，非 0 */
  win_rate: number | null;
  /** 盈亏比 = 平均盈利 / 平均亏损；无亏损笔时为 null（不输出 Infinity） */
  profit_loss_ratio: number | null;
  avg_holding_days: number | null;
  /** 累计已实现盈亏（元，仅样本周期） */
  realized_pnl_total: number | null;
  total_trade_count: number;
  /**
   * 当前持仓中**仍浮亏**的标的数（#2773），必须与胜率并列展示。
   *
   * 为什么它是必需项而不是彩蛋：胜率只统计已清仓周期，套牢不卖的浮亏不在分母里，
   * 于是胜率天然偏乐观。只看胜率而不看这个数，等于只看被挑过的样本。
   *
   * `null` = 后端没算（未实现/降级），与 `0`（算了，一只都不亏）必须区分——
   * 混成 0 会在界面上显示成「持仓全部健康」，那是编数字。
   */
  unrealized_count: number | null;
  caveats: string[];
};

export type ClearedCyclesData = {
  cycles: ClearedCycle[];
  /**
   * 进行中但已减过仓的轮次。**只在 `include_open` 时非空**，且
   * **不进 `summary` 样本**——汇总只算已关闭轮次，两份混在一起用户加总永远对不上。
   * 也不受 `start_date` / `end_date` 裁剪（没有末卖日可裁，且「现在还持有多少」是点位事实）。
   */
  open_cycles?: ClearedCycle[];
  summary: ClearedCyclesSummary;
};

/**
 * 查询清仓周期统计（#2131，只读现算）。
 *
 * 不传 `ledger_id` = 家庭全部账户合并（产品级口径，与 XIRR/行为画像一致）；
 * `include_cash_equivalents` 默认 false（剔除货基/逆回购/cash，与复盘页 XIRR 同默认）。
 * `start_date` / `end_date`（#2774）按**末卖日**裁剪，缺省 = 投资以来。
 * `include_post_clear`（#2773）补「清仓后涨跌幅」，每个周期多出 4 个字段；
 * 默认 false 是因为它要额外查 `daily_worth`（锚点 + 最新），复盘页要这列就显式开。
 */
export function getClearedCycles(params?: {
  ledger_id?: number;
  /** 组合档（D135）；与 `ledger_id` 互斥。流水归属按**持仓**判定 */
  portfolio_id?: number;
  symbol?: string;
  include_cash_equivalents?: boolean;
  /** YYYY-MM-DD；缺省不限制下界 */
  start_date?: string;
  /** YYYY-MM-DD；缺省不限制上界 */
  end_date?: string;
  /** 补「清仓后涨跌幅」（#2773）；默认不开 */
  include_post_clear?: boolean;
  /**
   * 补轮内逐笔。默认关——逐笔把响应放大一个量级；
   * 只有要展示「这一轮怎么赚的」（轮次抽屉）才开。
   */
  include_legs?: boolean;
  /**
   * 补 `open_cycles`（进行中但已减过仓的轮次）。默认关；
   * 账户详情页 / 产品详情页的减仓视图要开。
   */
  include_open?: boolean;
}) {
  return http.request<ApiResponse<ClearedCyclesData>>(
    "get",
    BASE_URL + "cleared-cycles/",
    {
      params
    }
  );
}
