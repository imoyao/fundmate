// 自选体检只读接口（#3724）：请求时也零外部数据调用。
import { http } from "@/utils/http";

export interface FundCheckupMetricSet {
  sharpe: number | null;
  annual_return: number | null;
  max_drawdown: number | null;
  current_drawdown: number | null;
  [key: string]: number | null;
}

/** 当前持仓摘要（仅当该基金在家庭当前持仓里才有值；仅自选为 null）。 */
export interface FundCheckupHolding {
  /** 持仓市值（元，两位小数）。 */
  market_value: number;
  /** 持仓浮盈亏（元，两位小数）。 */
  pnl: number;
  /** 收益率（百分数：18.4 表示 +18.40%）；成本为 0 时为 null。 */
  pnl_percent: number | null;
  /** 持仓市值占投资类总市值的比例（百分数：12 表示 12%），与自选页「持仓市值」列同分母；
   *  分母取不到（无投资类资产 / 接口未给）时为 null，前端隐藏比例行而不是显示 0%。 */
  weight_pct: number | null;
  /** 浮亏额占投资类总市值的比例（百分数）：这笔浮亏拖累组合多少；盈利时为 0。 */
  loss_drag_pct: number | null;
  /** 持有份额（四位小数）。 */
  quantity: number;
  /** 持仓成本价（元，四位小数）；份额为 0 时为 null。 */
  cost_price: number | null;
  /** 归属账户名（去重排序）。 */
  accounts: string[];
  /** 最早确认日起算的持有天数；无确认日期时为 null。 */
  holding_days: number | null;
}

export interface FundCheckupItem {
  symbol: string;
  fund_name: string | null;
  source: "holding" | "watchlist" | "both";
  data_status: "ok" | "missing";
  /** 持仓摘要：source 为 watchlist 或不再持有仓位时为 null。 */
  holding: FundCheckupHolding | null;
  metrics: FundCheckupMetricSet;
  managers: Array<{ name: string; days_in_office: number | null }>;
  peer_percentile: Record<string, number | null>;
  scale: number | null;
  labels: string[];
  /** 事实异常标签（大仓位浮亏/浮亏拖累较大/回撤大/规模小/同类靠后/任期短）；「数据不足」不算异常。 */
  abnormal_labels: string[];
  /** 是否异常：默认视图只列这些，其余折叠。 */
  is_abnormal: boolean;
}

export interface FundCheckupData {
  as_of: string;
  items: FundCheckupItem[];
  coverage: {
    requested: number;
    with_metrics: number;
    missing: number;
    abnormal: number;
  };
  caveats: string[];
}

export interface FundCheckupResponse {
  data: FundCheckupData;
  message: string;
}

export const getFundCheckup = () =>
  http.get<FundCheckupResponse, unknown>("/api/products/fund-checkup/");
