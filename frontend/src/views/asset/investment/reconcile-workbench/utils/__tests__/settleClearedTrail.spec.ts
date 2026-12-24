import { describe, expect, it } from "vitest";
import {
  ledgerTransactionsRoute,
  settleClearedLedgerRoute
} from "../settleClearedTrail";

describe("settleClearedLedgerRoute", () => {
  it("跳到账本详情的交易记录 Tab，并按产品代码筛选", () => {
    expect(settleClearedLedgerRoute(20, "025476")).toEqual({
      name: "LedgerDetail",
      params: { id: "20" },
      query: { tab: "transactions", search: "025476" }
    });
  });

  it("没有代码时只带交易 Tab，不写空 search", () => {
    expect(settleClearedLedgerRoute(7, "  ")).toEqual({
      name: "LedgerDetail",
      params: { id: "7" },
      query: { tab: "transactions" }
    });
  });

  it("缺账本 id 时不生成跳转，避免跳到无主详情页", () => {
    expect(settleClearedLedgerRoute(null, "SH113672")).toBeNull();
    expect(settleClearedLedgerRoute(undefined, "SH113672")).toBeNull();
    expect(ledgerTransactionsRoute(null, "SH113672")).toBeNull();
  });

  it("通用账本流水路由与旧函数同源", () => {
    expect(ledgerTransactionsRoute(20, "025476")).toEqual(
      settleClearedLedgerRoute(20, "025476")
    );
    expect(ledgerTransactionsRoute(7, null)).toEqual({
      name: "LedgerDetail",
      params: { id: "7" },
      query: { tab: "transactions" }
    });
  });
});
