// frontend/src/api/thermometers.ts
// 温度计矩阵（GET /api/thermometers/）：公共温度人人可看；带身份时追加
// 「哪个温度计和我的产品有关」与跨档提醒结果。
import { http } from "@/utils/http";

/** 五档区间名（与后端 registry / 红利温度计同阈值） */
export type ThermometerZone =
  "超低温" | "低温" | "中温" | "高温" | "超高温" | "";

export interface ThermometerCard {
  key: string;
  name: string;
  group: string;
  group_name: string;
  description: string;
  signal: string;
  unit: string;
  link: string;
  /** 能力声明（#3571）：UI 按此降级，不再靠 trend/extra 空数组猜能力 */
  has_history: boolean;
  /** generic=通用五档 / custom=自定义区间（仍可贴档）/ none=语义未实证不贴档 */
  zone_scheme: "generic" | "custom" | "none";
  /** 是否参与产品绑定；false 的卡不展示「相关产品」行 */
  bindable: boolean;
  /** null = 还没有数据（不是 0，0 会被读成超低温） */
  value: number | null;
  level: string;
  zone: ThermometerZone;
  zone_range: string;
  as_of: string | null;
  percentile: number | null;
  history_days: number;
  history_from: string | null;
  delta_30d: number | null;
  trend: number[];
  bound: {
    count: number;
    names: string[];
    holding_count?: number;
    needs_review?: number;
  };
  extra: {
    fallback?: boolean;
    no_history?: boolean;
    partial_history?: boolean;
    breakdown?: { valuation?: number; crowding?: number; sentiment?: number };
    backtest?: Array<{
      period: string;
      /** 上游代号 1_year 的中文展示（'1年'）；未知代号回退 period */
      period_label?: string;
      avg_return: string;
      win_rate: string;
    }>;
    zone_note?: string;
    zone_distribution?: Record<string, number>;
  };
}

export interface BoundProduct {
  symbol: string;
  name: string;
  origin: "holding" | "watch";
  key: string;
  confidence: "high" | "medium" | "low";
  reason: string;
  needs_review: boolean;
}

export interface ThermometerMatrixResponse {
  data: {
    as_of: string;
    items: ThermometerCard[];
    products: BoundProduct[];
    bindings: Record<
      string,
      {
        count: number;
        names: string[];
        holding_count: number;
        needs_review: number;
      }
    >;
    alert_created: number;
    alert_error: string | null;
  };
  message: string;
}

export const getThermometerMatrix = () => {
  return http.get<ThermometerMatrixResponse, unknown>("/api/thermometers/");
};
