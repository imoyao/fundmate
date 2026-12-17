// 自选体检只读接口（#3724）：请求时也零外部数据调用。
import { http } from "@/utils/http";

export interface FundCheckupMetricSet {
  sharpe: number | null;
  annual_return: number | null;
  max_drawdown: number | null;
  current_drawdown: number | null;
  [key: string]: number | null;
}

export interface FundCheckupItem {
  symbol: string;
  fund_name: string | null;
  source: "holding" | "watchlist" | "both";
  data_status: "ok" | "missing";
  metrics: FundCheckupMetricSet;
  managers: Array<{ name: string; days_in_office: number | null }>;
  peer_percentile: Record<string, number | null>;
  scale: number | null;
  labels: string[];
  /** 事实异常标签（回撤大/规模小/同类靠后/任期短）；「数据不足」不算异常。 */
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
