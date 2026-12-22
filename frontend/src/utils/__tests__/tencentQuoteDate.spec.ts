/**
 * 腾讯行情解析的「价点日期」口径（`parseTencentQuote`，源 CNB #1864）。
 *
 * 判据来自一个跨日假数：旧实现把 `priceDate` 取成 `formatDate(new Date())`——
 * 用**本地今天**而不是数据源自带的时间戳。于是休市日 / 次日开盘前打开页面时，
 * 昨天的收盘价会被 `isConfirmedQuote` 判成「今天的确认价」，「当日盈亏」显示
 * 的是一个不该存在的数（拿 T-1 当 T）。
 *
 * 腾讯股票串的 `parts[30]` 是 `YYYYMMDDHHMMSS`，日期就在里面，直接取它。
 */
import { describe, expect, it } from "vitest";
import { parseTencentQuote } from "../realtimeDataSources";

/** 造一条腾讯股票串：索引 3=现价 4=昨收 30=时间戳 32=涨跌幅 */
function stockRaw(price: string, prevClose: string, ts: string, pct: string) {
  const parts = new Array(52).fill("");
  parts[3] = price;
  parts[4] = prevClose;
  parts[30] = ts;
  parts[32] = pct;
  return parts.join("~");
}

describe("parseTencentQuote：价点日期取数据源自带时间戳", () => {
  it("时间戳是 2026-12-21 → priceDate 就是 2026-12-21（不是本地今天）", () => {
    const q = parseTencentQuote(
      stockRaw("1500.93", "1516.44", "20261221161441", "-1.02"),
      "SH600519",
      "stock"
    );
    expect(q).not.toBeNull();
    expect(q?.priceDate).toBe("2026-12-21");
    expect(q?.priceTime).toBe("16:14");
    expect(q?.updateTime).toBe("2026-12-21 16:14");
  });

  it("隔日打开页面：昨天的收盘价不会被标成今天", () => {
    const yesterday = "20261221150000";
    const q = parseTencentQuote(
      stockRaw("10.00", "9.80", yesterday, "2.04"),
      "SZ000001",
      "stock"
    );
    // 关键：priceDate 必须来自串里，而不是运行时的「今天」
    expect(q?.priceDate).toBe("2026-12-21");
  });

  it("时间戳缺失 → priceDate 为 null（不拿本地日期顶上）", () => {
    const parts = new Array(52).fill("");
    parts[3] = "10.00";
    parts[4] = "9.80";
    parts[32] = "2.04";
    const q = parseTencentQuote(parts.join("~"), "SZ000001", "stock");
    expect(q).not.toBeNull();
    expect(q?.priceDate).toBeNull();
  });

  it("现价非数 → null（不编价）", () => {
    expect(
      parseTencentQuote(
        stockRaw("", "9.80", "20261221150000", "0"),
        "SZ000001",
        "stock"
      )
    ).toBeNull();
  });
});
