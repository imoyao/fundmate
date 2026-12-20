// src/api/market.ts
// 探市·大类资产观察 接口（#1436 / #1444 收口实现）
import { http } from "@/utils/http";

/** ⚡ 异动判定（docs/features/market-explorer.md §5.5 双线规则）；未触发为 null */
export interface MarketAnomaly {
  /** 是否亮 ⚡（本类型只在命中时下发，恒为 true；保留字段便于前端显式判断） */
  triggered: boolean;
  /** 命中路径：sigma=线1(自身波动率) / abs=线2(绝对阈值) / both=两条都命中 */
  rule: "sigma" | "abs" | "both";
  /** 当日涨跌幅(%) */
  today_pct: number;
  /** 近 sigma_window 个交易日的日收益标准差(%) */
  sigma: number | null;
  /** |今日涨跌| / sigma 的倍数 */
  multiple: number | null;
  /** 波动率窗口（交易日） */
  sigma_window: number;
  /** 倍数阈值（线 1 上限） */
  sigma_multiple: number;
  /** 绝对阈值(%)（线 2） */
  abs_threshold: number;
  /** 规则自述文案（非新闻事实，见后端 notes 说明） */
  basis_note: string;
}

/** 单个资产项 */
export interface MarketAsset {
  key: string;
  name: string;
  category: string;
  /** 是否可取数；false = 软占位（缺源 / 决策占位） */
  available: boolean;
  /** 当日涨跌幅(%)；软占位为 null */
  change_pct: number | null;
  /** 该资产所属交易日（北京） */
  trade_date: string | null;
  /** 实际取到时刻（北京） */
  data_asof: string | null;
  /** 相对位置（分位）信息；不可得为 null */
  position: {
    percentile: number;
    label: string;
    basis: string;
    window: number;
  } | null;
  /** ⚡ 异动信息；未命中为 null */
  anomaly: MarketAnomaly | null;
  /** 口径提示（商品含夜盘 / 汇率非 DXY 等） */
  caliber: string | null;
  /** 不可得原因（软占位小字） */
  reason: string | null;
}

/** 单个分组 */
export interface MarketGroup {
  category: string;
  assets: MarketAsset[];
}

/** 债券收益率轨（best-effort，可能 null） */
export interface BondYield {
  cn_10y: number;
  cn_10y_change_bp: number;
  us_10y?: number;
  us_10y_change_bp?: number;
}

export interface MarketOverviewResponse {
  data: {
    /** 数据生成时刻（北京） */
    updated_at: string;
    /** 各市场数据截止口径说明 */
    as_of_note: string;
    groups: MarketGroup[];
    /** 软占位资产数量 */
    unavailable_count: number;
    /** ⚡ 异动命中的资产数量 */
    anomaly_count: number;
    bond_yield: BondYield | null;
    /** 全局口径备注 */
    notes: string[];
  };
  message: string;
}

/**
 * 获取探市大类资产观察
 * @param force 是否强制刷新后端缓存（默认 false）
 *
 * 单独放宽 timeout：该接口首屏为**多源实时取数**（后端已并发化），
 * 冷缓存实测约 12s，远超全局默认 10s（utils/http/index.ts），
 * 故此处按接口覆盖为 25s；命中后端 30 分钟缓存时 <0.1s。
 */
export const getMarketOverview = (force = false) => {
  return http.get<MarketOverviewResponse, unknown>(
    `/api/market/overview/${force ? "?force=true" : ""}`,
    undefined,
    { timeout: 25000 }
  );
};

// ── 行业 PB-ROE 散点（#2481）──
// 韭圈儿免登录源，日频快照（sync/jobs/industry_pbroe_job.py）读库即回。
// 口径：ROE 为 TTM（**可负**——负盈利行业在 PB-ROE 模型下有效，图表不得裁掉负轴），
// PB 为最新；update_time 是上游数据日期，前端须原样标注「数据更新至 X」。

/** 单个行业散点 */
export interface IndustryPbroePoint {
  industry: string;
  /** ROE(%)，TTM；可负 */
  roe: number | null;
  /** PB，最新 */
  pb: number | null;
}

export interface IndustryPbroeData {
  title: string;
  x_label: string;
  y_label: string;
  /** 上游数据日期（YYYY-MM-DD）；null = 上游未给（理论不存在，解析层有兜底） */
  update_time: string | null;
  series: IndustryPbroePoint[];
  /** 本地落库日（YYYY-MM-DD） */
  collected_at: string;
  source: string;
}

export interface IndustryPbroeResponse {
  /** 无快照（job 失败日 / 从未成功）时为 null，前端显示「暂无数据」 */
  data: IndustryPbroeData | null;
  message: string;
}

export const getIndustryPbroe = () => {
  return http.get<IndustryPbroeResponse, unknown>(
    "/api/market/industry-pbroe/"
  );
};

/** 行业恐贪单条（#2479 · 韭圈儿 ins-emotion，免登录） */
export interface IndustryEmotionItem {
  /** 上游原文（如「军工PH值」），契约要求保留不解读 */
  name: string;
  /** 展示派生：去掉指标后缀的行业名（军工）；解析不出时 = name 原文 */
  industry: string;
  /** 指标后缀（PH/TF）。上游原文、语义未实证，仅透出不解读 */
  metric: string | null;
  /** 恐贪值 0-100 */
  value: number | null;
  /** 该指标在库内的自建历史累积天数（含当日）；1 = 当日首次出现 */
  history_days: number;
}

export interface IndustryEmotionData {
  /** 快照日期（YYYY-MM-DD）= 最新 collected_at */
  updated_at: string;
  /** value 降序；上游每次只返回轮换的少数行业，清单逐日可能不同 */
  items: IndustryEmotionItem[];
  source: string;
}

export interface IndustryEmotionResponse {
  /** 无快照（job 从未成功）时为 null，前端显示「暂无数据」 */
  data: IndustryEmotionData | null;
  message: string;
}

export const getIndustryEmotion = () => {
  return http.get<IndustryEmotionResponse, unknown>(
    "/api/market/industry-emotion/"
  );
};

// ── 中欧财富/qiangungun 本周值得投（投资价值分，非估值温度）──
export interface QiangungunIndustryItem {
  name: string;
  /** 投资价值分（高=相对更值得投），不是温度 */
  score: number | null;
  /** 上游七档建议文案（谨慎/观望/中性/中性乐观/看好/推荐） */
  advice: string;
  history_days: number;
  /** 相对上一次快照的分数变化 */
  change: number | null;
}

export interface QiangungunIndustryData {
  updated_at: string;
  items: QiangungunIndustryItem[];
  source: string;
}

export const getQiangungunIndustry = () => {
  return http.get<
    { data: QiangungunIndustryData | null; message: string },
    unknown
  >("/api/market/qiangungun-industry/");
};

export interface QiangungunSignalData {
  updated_at: string;
  title: string | null;
  abstract: string | null;
  synthesize_view: string | null;
  departure_date: string | null;
  current_work_day: string | null;
  end_date: string | null;
  /** 投资分七档规则 */
  param: Record<string, unknown>;
  source: string;
}

export const getQiangungunSignal = () => {
  return http.get<
    { data: QiangungunSignalData | null; message: string },
    unknown
  >("/api/market/qiangungun-signal/");
};

// ── 中欧财富（qiangungun）股债性价比打分（投资价值分，非估值温度）──
export interface QiangungunStockBondData {
  /** 上游业务日期（周度打分真实日期，非采集时刻） */
  updated_at: string;
  /** 距今自然日数 */
  age_days: number | null;
  /** 数据陈旧（上游停更超 14 天容差），前端须提示 */
  stale: boolean;
  /** 当前股债性价比投资分（高=相对更值得配股票），不是温度 */
  score: number | null;
  /** 周度历史序列 */
  series: Array<{ date: string; score: number }>;
  level: string | null;
  advice: string | null;
  steady_recommend: string | null;
  adv_recommend: string | null;
  trend: string | null;
  strategy: string | null;
  signal_guide: string | null;
  source: string;
}

export const getQiangungunStockBond = () => {
  return http.get<
    { data: QiangungunStockBondData | null; message: string },
    unknown
  >("/api/market/qiangungun-stockbond/");
};
