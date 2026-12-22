/**
 * 场外基金批量估值（天天 `FundValuationLast`）单条 → 报价的归一（#1864）。
 *
 * ## 为什么单独成模块
 *
 * 该接口在**净值公布后**会把估算字段清空，只留官方净值——实测（2026-12-21 23:00）：
 *
 *     {"FCODE":"001414","GSZ":null,"GSZZL":null,"NAV":1.0714,"NAVCHGRT":3.06,"PDATE":"2026-12-21"}
 *
 * 旧解析器只认 `GSZ`，`isNaN(price)` 就把整条估值丢掉 → 收盘后该基金的「当日盈亏」
 * 恒为 `—`（用户反馈：股票和基金都没有当日盈亏）。而 `NAV + NAVCHGRT + PDATE=今天`
 * 正是「今日已确认净值」那份价，必须用上。
 *
 * 抽成纯函数才有得测：`realtimeDataSources.ts` 是 JSONP + DOM 模块，vitest 是 node
 * 环境跑不了它（与 `quoteStatus.ts` / `marketHours.ts` 同一手法）。
 */

/** 天天批量估值的单条入参（`FIELDS=…,GSZ,NAV,NAVCHGRT,PDATE`） */
export interface ValuationBatchItem {
  FCODE?: string;
  SHORTNAME?: string;
  GSZ?: string | null;
  GSZZL?: string | null;
  GZTIME?: string | null;
  NAV?: string | null;
  /** 当日净值涨跌幅（%）：净值公布后 GSZ/GSZZL 为空，只有它还有值 */
  NAVCHGRT?: string | null;
  PDATE?: string | null;
}

/** 归一后的报价（字段名与 `realtimeDataSources.Quote` 对齐，此处只列本模块产出的） */
export interface ParsedFundQuote {
  symbol: string;
  currentPrice: number;
  changePct: number;
  /** 官方确认价（单位净值）：净值公布后即当日净值 */
  officialPrice: number | null;
  /** 价点日期（净值日期）；确认态判据用它，不靠本地时钟 */
  priceDate: string | null;
  updateTime: string;
  name?: string;
}

const num = (raw: string | null | undefined): number => {
  const v = parseFloat(raw ?? "");
  return Number.isFinite(v) ? v : NaN;
};

/**
 * 单条 → 报价。**两种时态**都要能出值：
 *
 * - 盘中：`GSZ` / `GSZZL` 有值 → 用估算净值（估值态）；
 * - 净值公布后：`GSZ` 被清空 → 回退官方净值 `NAV` + `NAVCHGRT`（确认态）。
 *
 * 三者都没有（源端没这只基 / 字段全空）→ `null`，由调用方走降级通道，不编数。
 */
export function parseFundValuationItem(
  it: ValuationBatchItem,
  today: string
): ParsedFundQuote | null {
  const symbol = String(it.FCODE || "").toUpperCase();
  if (!symbol) return null;

  const nav = num(it.NAV);
  const officialPrice = Number.isFinite(nav) && nav > 0 ? nav : null;

  let price = num(it.GSZ);
  let changePct = num(it.GSZZL);
  if (!Number.isFinite(price) && officialPrice != null) {
    // 已公布净值：官方净值即当日价，涨跌幅取 NAVCHGRT
    price = officialPrice;
    changePct = num(it.NAVCHGRT);
  }
  if (!Number.isFinite(price)) return null;

  return {
    symbol,
    currentPrice: price,
    changePct: Number.isFinite(changePct) ? changePct : 0,
    officialPrice,
    priceDate: it.PDATE || null,
    updateTime: it.GZTIME || `${today} 00:00`,
    name: it.SHORTNAME
  };
}
