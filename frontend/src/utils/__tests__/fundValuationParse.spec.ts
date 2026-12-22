/**
 * 场外基金批量估值解析（`parseFundValuationItem`，源 CNB #1864）。
 *
 * 判据来自**真实响应**：净值公布后天天 `FundValuationLast` 把估算字段清空——
 *
 *     {"FCODE":"001414","GSZ":null,"GSZZL":null,"NAV":1.0714,"NAVCHGRT":3.06,"PDATE":"2026-12-21"}
 *
 * 旧解析器只认 `GSZ` ⇒ 整条被丢弃 ⇒ 收盘后该基金「当日盈亏」恒 `—`。
 */
import { describe, expect, it } from "vitest";
import { parseFundValuationItem } from "../fundValuationParse";

const TODAY = "2026-12-21";

describe("parseFundValuationItem：盘中估值态", () => {
  it("GSZ / GSZZL 有值 → 用估算净值（估值态）", () => {
    const q = parseFundValuationItem(
      {
        FCODE: "110022",
        SHORTNAME: "易方达消费行业股票A",
        GSZ: "3.1000",
        GSZZL: "1.01",
        GZTIME: "2026-12-21 14:30",
        NAV: "3.069",
        NAVCHGRT: "-0.13",
        PDATE: "2026-12-19"
      },
      TODAY
    );
    expect(q).toMatchObject({
      symbol: "110022",
      currentPrice: 3.1,
      changePct: 1.01,
      officialPrice: 3.069,
      priceDate: "2026-12-19"
    });
  });
});

describe("parseFundValuationItem：净值公布后（确认态）", () => {
  it("GSZ / GSZZL 被清空 → 回退官方净值 + NAVCHGRT（#1864 根因）", () => {
    const q = parseFundValuationItem(
      {
        FCODE: "001414",
        SHORTNAME: "国联鑫起点混合C",
        GSZ: null,
        GSZZL: null,
        GZTIME: null,
        NAV: "1.0714",
        NAVCHGRT: "3.06",
        PDATE: "2026-12-21"
      },
      TODAY
    );
    expect(q).not.toBeNull();
    expect(q).toMatchObject({
      symbol: "001414",
      currentPrice: 1.0714,
      changePct: 3.06,
      officialPrice: 1.0714,
      priceDate: "2026-12-21"
    });
  });

  it("GSZ 是空串（非 null）同样回退官方净值", () => {
    const q = parseFundValuationItem(
      { FCODE: "110022", GSZ: "", GSZZL: "", NAV: "3.069", NAVCHGRT: "-0.13" },
      TODAY
    );
    expect(q).toMatchObject({ currentPrice: 3.069, changePct: -0.13 });
  });

  it("净值日已推到当天 → priceDate 即今天（确认态判据靠它，不靠本地时钟）", () => {
    const q = parseFundValuationItem(
      {
        FCODE: "005827",
        GSZ: null,
        GSZZL: null,
        NAV: "1.3761",
        NAVCHGRT: "-0.2537",
        PDATE: "2026-12-21"
      },
      TODAY
    );
    expect(q?.priceDate).toBe(TODAY);
  });
});

describe("parseFundValuationItem：缺失不编数", () => {
  it("GSZ 与 NAV 都没有 → null（交给降级通道，不写 0）", () => {
    expect(
      parseFundValuationItem({ FCODE: "001414", GSZ: null, NAV: null }, TODAY)
    ).toBeNull();
  });

  it("NAV 非正 / 非数 → 不当官方价", () => {
    const q = parseFundValuationItem(
      { FCODE: "001414", GSZ: "1.2", GSZZL: "0.5", NAV: "0", NAVCHGRT: "1" },
      TODAY
    );
    expect(q?.officialPrice).toBeNull();
    expect(q?.currentPrice).toBe(1.2);
  });

  it("没有 FCODE → null", () => {
    expect(parseFundValuationItem({ GSZ: "1.0" }, TODAY)).toBeNull();
  });
});
