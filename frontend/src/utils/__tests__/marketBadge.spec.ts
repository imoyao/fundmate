/**
 * 市场徽标（交易所级）判据回归（源 CNB #1684 四轮）。
 *
 * 徽标是**消歧工具**，判据只有两条：不猜、不编。
 * - 只认**已带的**交易所前缀（`SH` / `SZ` / `BJ` / `HK`）与 `market` / `venue` /
 *   `asset_type` 缺省表 —— 绝不从裸 6 位码推交易所（`004369` 场外裸码被推成
 *   `SZ004369` 是实测踩过的坑，见 `backend/app/core/venues.py`）；
 * - 判不出来就返回空串（调用方据此不渲染），**宁可没有徽标，不要错标**。
 */
import { describe, expect, it } from "vitest";
import { marketBadgeOf } from "@/utils/marketBadge";

describe("marketBadgeOf · 交易所前缀（库内事实，只读不猜）", () => {
  it("带前缀的 A 股 / 港股直接读前缀", () => {
    expect(marketBadgeOf({ symbol: "SH600519", asset_type: "stock" })).toBe(
      "沪"
    );
    expect(marketBadgeOf({ symbol: "SZ000001", asset_type: "stock" })).toBe(
      "深"
    );
    expect(marketBadgeOf({ symbol: "BJ830799", asset_type: "stock" })).toBe(
      "北"
    );
    expect(marketBadgeOf({ symbol: "HK00700", asset_type: "stock" })).toBe(
      "港"
    );
  });

  it("后缀形态（00700.HK / AAPL.US / 600519.SH）与 US: 前缀也认", () => {
    expect(marketBadgeOf({ symbol: "00700.HK" })).toBe("港");
    expect(marketBadgeOf({ symbol: "AAPL.US" })).toBe("美");
    expect(marketBadgeOf({ symbol: "600519.SH" })).toBe("沪");
    expect(marketBadgeOf({ symbol: "US:AAPL" })).toBe("美");
    expect(marketBadgeOf({ symbol: "CRYPTO:BTC" })).toBe("");
  });

  it("前缀后不是数字（`SHELF` 之类）不算交易所前缀", () => {
    expect(marketBadgeOf({ symbol: "SHELF" })).toBe("");
  });
});

describe("marketBadgeOf · market 字段（两种词表都收，CN_A 不推向交易所）", () => {
  it("命名空间（watchlist）与契约市场（positions）都认", () => {
    expect(marketBadgeOf({ symbol: "600519", market: "SH" })).toBe("沪");
    expect(marketBadgeOf({ symbol: "000001", market: "SZ" })).toBe("深");
    expect(marketBadgeOf({ symbol: "00700", market: "HK" })).toBe("港");
    expect(marketBadgeOf({ symbol: "00700", market: "CN_HK" })).toBe("港");
    expect(marketBadgeOf({ symbol: "AAPL", market: "US" })).toBe("美");
  });

  it("CN_A 不推向任何交易所（裸码 A 股与场外基金共用同一空间）", () => {
    expect(marketBadgeOf({ symbol: "004369", market: "CN_A" })).toBe("");
  });
});

describe("marketBadgeOf · venue / asset_type 缺省（与 core/venues.py 同表）", () => {
  it("显式 venue=OTC → 场外；EXCHANGE 不给徽标（前缀已表达，无前缀则是猜）", () => {
    expect(
      marketBadgeOf({ symbol: "001414", venue: "OTC", asset_type: "fund" })
    ).toBe("场外");
    expect(
      marketBadgeOf({ symbol: "970164", venue: "EXCHANGE", asset_type: "etf" })
    ).toBe("");
  });

  it("asset_type 缺省：基金/货基 → 场外；指数 → 指数；股票/ETF 不推交易所", () => {
    expect(marketBadgeOf({ symbol: "004369", asset_type: "fund" })).toBe(
      "场外"
    );
    expect(marketBadgeOf({ symbol: "004369", asset_type: "money_fund" })).toBe(
      "场外"
    );
    expect(marketBadgeOf({ symbol: "000300", asset_type: "index" })).toBe(
      "指数"
    );
    // 裸码 A 股给不出交易所（不按代码段猜）⇒ 无徽标
    expect(marketBadgeOf({ symbol: "600519", asset_type: "stock" })).toBe("");
    expect(marketBadgeOf({ symbol: "510300", asset_type: "etf" })).toBe("");
    expect(marketBadgeOf({ symbol: "127050", asset_type: "bond" })).toBe("");
  });
});

describe("marketBadgeOf · 边界：认不出就不编一个", () => {
  it("无任何线索 → 空串", () => {
    expect(marketBadgeOf({})).toBe("");
    expect(marketBadgeOf({ symbol: "", asset_type: "" })).toBe("");
    expect(marketBadgeOf({ symbol: "MGR_0001", asset_type: "manager" })).toBe(
      ""
    );
    expect(marketBadgeOf({ symbol: "ZH000001", asset_type: "portfolio" })).toBe(
      ""
    );
  });

  it("大小写/空白不敏感", () => {
    expect(marketBadgeOf({ symbol: " sh600519 " })).toBe("沪");
    expect(marketBadgeOf({ symbol: "004369", venue: " otc " })).toBe("场外");
  });
});
