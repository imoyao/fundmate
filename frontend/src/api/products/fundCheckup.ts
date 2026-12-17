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
  labels: string[];
}

export interface FundCheckupData {
  as_of: string;
  items: FundCheckupItem[];
  coverage: { requested: number; with_metrics: number; missing: number };
  caveats: string[];
}

export interface FundCheckupResponse {
  data: FundCheckupData;
  message: string;
}

export const getFundCheckup = () =>
  http.get<FundCheckupResponse, unknown>("/api/products/fund-checkup/");
