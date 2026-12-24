/**
 * 交易流水筛选/分页/视图 URL 持久化守卫（#3865）。
 *
 * 回归形态：筛选/页码/视图只存在组件 ref，离开页面再回来全部重置；
 * `?symbol=` 已能读写但其它筛选没有。判据分两层：
 *   1. 纯函数往返：decode/encode/sameQuery 的默认值、非法值、重复键、未知键保留；
 *   2. 页面接线：页面走 composable 的 applyQuery/syncQuery，不再自写 router.replace。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import {
  decodeTransactionQuery,
  encodeTransactionQuery,
  sameQuery,
  type TransactionQueryState
} from "../transactionQuery";
import type { LocationQuery } from "vue-router";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const page = read("../../TransactionList.vue");

function fullState(): TransactionQueryState {
  return {
    filters: {
      type: "sell",
      assetType: "fund",
      status: "success",
      timeRange: "custom",
      customDate: [new Date("2026-01-01"), new Date("2026-03-31")],
      ledgerId: 3,
      symbol: "510300"
    },
    currentPage: 2,
    pageSize: 20,
    viewMode: "timeline"
  };
}

describe("交易流水 query 编解码（#3865）", () => {
  it("decode 恢复全部字段：筛选/账户/日期/页码/视图/产品", () => {
    const s = decodeTransactionQuery({
      type: "sell",
      asset: "fund",
      status: "success",
      range: "custom",
      from: "2026-01-01",
      to: "2026-03-31",
      ledger: "3",
      page: "2",
      size: "20",
      view: "timeline",
      symbol: "510300"
    } as LocationQuery);
    expect(s.filters.type).toBe("sell");
    expect(s.filters.assetType).toBe("fund");
    expect(s.filters.status).toBe("success");
    expect(s.filters.timeRange).toBe("custom");
    expect(s.filters.customDate?.[0].toISOString().slice(0, 10)).toBe(
      "2026-01-01"
    );
    expect(s.filters.ledgerId).toBe(3);
    expect(s.filters.symbol).toBe("510300");
    expect(s.currentPage).toBe(2);
    expect(s.pageSize).toBe(20);
    expect(s.viewMode).toBe("timeline");
  });

  it("decode 非法值回落默认，不让 URL 把状态带脏", () => {
    const s = decodeTransactionQuery({
      page: "abc",
      size: "0",
      view: "hack",
      ledger: "0",
      from: "2026-01-01",
      to: "not-a-date"
    } as LocationQuery);
    expect(s.currentPage).toBe(1);
    expect(s.pageSize).toBe(10);
    expect(s.viewMode).toBe("table");
    expect(s.filters.ledgerId).toBeNull();
    expect(s.filters.customDate).toBeNull();
  });

  it("decode 重复 query 取第一个（与 symbol 同口径，避免数组参数）", () => {
    const s = decodeTransactionQuery({
      type: ["sell", "buy"],
      symbol: ["510300", "510500"]
    } as unknown as LocationQuery);
    expect(s.filters.type).toBe("sell");
    expect(s.filters.symbol).toBe("510300");
  });

  it("encode 默认值不写、未知 query 原样保留", () => {
    const empty: TransactionQueryState = {
      filters: {
        type: "",
        assetType: "",
        status: "",
        timeRange: "",
        customDate: null,
        ledgerId: null,
        symbol: ""
      },
      currentPage: 1,
      pageSize: 10,
      viewMode: "table"
    };
    expect(encodeTransactionQuery(empty)).toEqual({});
    expect(encodeTransactionQuery(empty, { utm: "x", symbol: "old" })).toEqual({
      utm: "x"
    });
  });

  it("encode/decode 往返一致（含日期与视图）", () => {
    const state = fullState();
    const query = encodeTransactionQuery(state);
    expect(query).toEqual({
      type: "sell",
      asset: "fund",
      status: "success",
      range: "custom",
      from: "2026-01-01",
      to: "2026-03-31",
      ledger: "3",
      symbol: "510300",
      page: "2",
      size: "20",
      view: "timeline"
    });
    expect(decodeTransactionQuery(query)).toEqual(state);
  });

  it("sameQuery 按值比较、数组取首值、键顺序无关", () => {
    expect(
      sameQuery({ type: "sell", page: "2" }, { page: "2", type: "sell" })
    ).toBe(true);
    expect(
      sameQuery({ type: ["sell", "buy"] } as unknown as LocationQuery, {
        type: "sell"
      })
    ).toBe(true);
    expect(sameQuery({ type: "sell" }, { type: "buy" })).toBe(false);
    expect(sameQuery({ type: "sell" }, {})).toBe(false);
  });
});

describe("页面接线（#3865）", () => {
  it("页面走 composable 的 applyQuery，不再自写 router.replace/route.query.symbol", () => {
    expect(page).toContain("useTransactionQuery(");
    expect(page).toContain("applyQuery();");
    expect(page).not.toContain("router.replace(");
    expect(page).not.toContain("route.query.symbol");
    expect(page).not.toContain("applySymbolFromQuery");
  });

  it("外部导航恢复后不重置页码（页码来自 URL，重置就丢了）", () => {
    expect(page).toContain("const reloadKeepPage = () => {");
    expect(page).toContain("  reloadKeepPage\n);");
    expect(page).toContain("currentPage.value = 1;\n  reloadKeepPage();");
  });
});
