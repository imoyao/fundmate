// frontend/src/types/nationalTeam.ts
// 「国家队ETF（汪汪队）」探市档的统一数据契约。
//
// 两个外部公开数据源：
//   · 主源 funddb（韭圈儿）：`ai2.jiucaishuo.com` 返回每日看板 URL 列表 → 取当日
//     HTML 内嵌的 `window.SNAPSHOT`（结构化 JSON，含 24 只、汇金年报持仓锚、规模、
//     份额历史序列）；
//   · 兜底/增强 da.cony.fun：3 个静态 JSON（实时上班信号 / 官方份额净申赎 / 策略回测），
//     覆盖 12 只，深市份额更新鲜。
// 两源归一到下方 `NtUnified`，页面只认这一套字段。

export type NtSource = "funddb" | "cony" | "fundfof";

// ============ fundfof「汪汪队跟踪」宽基申赎监控台（公开直调源） ============
// GET https://www.fundfof.com/api/market/national-team/dashboard → { success, data }
// CORS 全开（ACAO:*），T+1 收盘后更新；服务端已算好 956 日全历史 z-score。

/** 单只宽基 ETF 的成分明细 */
export interface NtFundfofConstituent {
  code: string;
  name: string;
  issuer: string;
}

/** 7 大宽基类别之一 */
export interface NtFundfofCategory {
  id: string;
  name: string;
  codes: string[];
  is_watch: boolean;
  constituents: NtFundfofConstituent[];
}

/** 某一类别的全历史序列（按 dates 下标对齐，长度 = n_days） */
export interface NtFundfofSeries {
  name: string;
  is_watch: boolean;
  /** 当日净申购（亿元） */
  inflow_yi: (number | null)[];
  /** 类别 z 值（60 交易日滚动，min30） */
  z: (number | null)[];
  /** 成交额放大倍数（当日 / 20 日均） */
  to_x20: (number | null)[];
  /** 连续同向交易日数 */
  streak: (number | null)[];
  /** 共振标记 */
  resonance: string[];
  n_buy: (number | null)[];
  n_sell: (number | null)[];
  n_total: (number | null)[];
  turnover_yi: (number | null)[];
}

/** 已验证的护盘/减持锚点 */
export interface NtFundfofAnchor {
  id: string;
  start: string;
  end: string;
  direction: "buy" | "sell";
  label: string;
  desc: string;
  source: string;
  verified: boolean;
}

/** 归并后的历史异动事件（相邻 ≤3 交易日同向合并） */
export interface NtFundfofAnomaly {
  start: string;
  end: string;
  category: string;
  categoryId: string;
  direction: "buy" | "sell";
  peakZ: number;
  days: number;
  cumYi: number;
  volX: number;
  anchor: string;
}

/** dashboard 接口 data 载荷 */
export interface NtFundfofDashboard {
  generated: string;
  latest_day: string;
  n_days: number;
  dates: string[];
  categories: NtFundfofCategory[];
  series: Record<string, NtFundfofSeries>;
  /** 托底信号综合指数（0-100，50 中性），按 dates 下标对齐 */
  composite: (number | null)[];
  /** 最新交易日 |z|≥3 的类别 */
  latest_anomalies: unknown[];
  anchors: NtFundfofAnchor[];
}

/** 页面某一"回放日"的切片（时间机器选中态） */
export interface NtFundfofDaySlice {
  idx: number;
  date: string;
  composite: number | null;
  categories: Array<{
    id: string;
    name: string;
    isWatch: boolean;
    z: number | null;
    inflowYi: number | null;
    streak: number | null;
    resonance: string;
    nBuy: number | null;
    nSell: number | null;
  }>;
}

/** funddb 每日看板 `window.SNAPSHOT.items[]` 的单只 ETF 快照 */
export interface FunddbItem {
  code: string;
  tcode: string;
  name: string;
  index: string;
  group: string;
  huijin_yi: number | null;
  price: number;
  prev_close: number;
  pct: number;
  amount_yi: number;
  amount_wan: number;
  mktcap_yi: number;
  shares: number;
  shares_yi: number;
  subscr_net_yi: number | null;
  prev_shares: number;
  outer_lots: number;
  inner_lots: number;
  turnover: number;
  ts: string;
  date: string;
  avg20_yi: number | null;
  tail_ratio: number | null;
  tail_ratio_base: number | null;
  tail_yi: number | null;
  tail_base_yi: number | null;
}

/** funddb 每日看板 `window.SNAPSHOT` 顶层结构 */
export interface FunddbSnapshot {
  generated_at: string;
  trade_date: string;
  source: string;
  huijin_basis: string;
  prev_share_date: string;
  latest_share_date: string;
  shares_note: string;
  items: FunddbItem[];
  /** date(YYYYMMDD) → { code: 份额(亿份) } */
  shares_history: Record<string, Record<string, number>>;
}

/** da.cony.fun `data.json`（实时上班信号） */
export interface ConySignalRow {
  code: string;
  name: string;
  group: string;
  price: number;
  chg: number;
  amt_yi: number;
  base_yi: number;
  ratio: number;
  net_yi: number;
}
export interface ConySignalData {
  updated: string;
  date: string;
  trading: boolean;
  pool_n: number;
  conclusion: { title: string; desc: string; level: string };
  summary: {
    ratio: number;
    amt_yi: number;
    base_yi: number;
    net_yi: number;
    weighted_chg: number;
    day_progress: number;
  };
  history: {
    days: { date: string; ratio: number; level: string; amt_yi: number }[];
    streak: number;
    work20: number;
  };
  rows: ConySignalRow[];
  caveat: string;
}

/** da.cony.fun `share_data.json`（官方份额净申赎） */
export interface ConyShareRow {
  code: string;
  name: string;
  exch: string;
  date: string;
  shares: number;
  price: number;
  d1: number;
  d5: number;
  d20: number;
  f1: number;
  f5: number;
  f20: number;
  days: number;
  insufficient: boolean;
}
export interface ConyShareData {
  updated: string;
  asof: string;
  source: string;
  note: string;
  windows: { d1: number; d5: number; d20: number };
  rows: ConyShareRow[];
}

/** da.cony.fun `etf_backtest_data.json`（策略回测） */
export interface ConyNStat {
  sig_avg: number;
  sig_win: number;
  sig_n: number;
  base_avg: number;
  edge: number;
  strong_avg: number;
  strong_win: number;
}
export interface ConyBacktestRow {
  name: string;
  group: string;
  code: string;
  N1: ConyNStat;
  N2: ConyNStat;
  N5: ConyNStat;
}
export interface ConyBacktestData {
  updated: string;
  period: string;
  method: string;
  results: ConyBacktestRow[];
}

/** da.cony.fun 三份 JSON 合集 */
export interface ConyBundle {
  data: ConySignalData;
  share: ConyShareData;
  backtest: ConyBacktestData;
}

// ======================= 统一模型（页面只认这套） =======================

export interface NtEtfRow {
  code: string;
  name: string;
  indexName: string;
  group: string;
  price: number | null;
  /** 日涨跌 % */
  pct: number | null;
  amountYi: number | null;
  sharesYi: number | null;
  /** 日净申赎（亿元） */
  netBuyYi: number | null;
  d1Yi: number | null;
  d5Yi: number | null;
  d20Yi: number | null;
  /** 汇金 2025 年报持仓（亿份）；watch 组 / 兜底源为 null */
  huijinYi: number | null;
  mktcapYi: number | null;
  avg20Yi: number | null;
  tailRatio: number | null;
  /** false = 深市份额可能滞后一天（无 cony 兜底时） */
  shareFresh: boolean;
}

export interface NtSignal {
  /** off / weak / strong */
  level: string;
  /** 未上班 / 弱 / 强 */
  levelLabel: string;
  /** 放量倍数（成交额 / 基线） */
  ratio: number | null;
  title: string;
  desc: string;
  amtYi: number | null;
  netYi: number | null;
  source: NtSource;
}

export interface NtWindows {
  d1: number | null;
  d5: number | null;
  d20: number | null;
}

export interface NtBacktest {
  period: string;
  method: string;
  source: NtSource;
  results: ConyBacktestRow[];
}

export interface NtUnified {
  /** 行情交易日（快照日） */
  asOf: string;
  /** 份额数据日 */
  shareDate: string;
  generatedAt: string;
  rows: NtEtfRow[];
  signal: NtSignal | null;
  windows: NtWindows | null;
  backtest: NtBacktest | null;
  /** 合计份额趋势（core 组合计份额，亿份） */
  trend: { dates: string[]; values: (number | null)[] };
  sourceStatus: {
    funddb: "ok" | "fail";
    cony: "ok" | "fail";
    fundfof: "ok" | "fail";
  };
  /** true = 主源 funddb 失败，已降级到 cony */
  degraded: boolean;
  note: string;
  /** 第三源：fundfof 宽基申赎监控台（失败为 null，不影响另两源） */
  fundfof: NtFundfofDashboard | null;
}
