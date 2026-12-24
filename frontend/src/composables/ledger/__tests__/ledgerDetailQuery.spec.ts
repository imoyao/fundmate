import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  ledgerDetailSearchFromQuery,
  ledgerDetailTabFromQuery
} from "../ledgerDetailQuery";

const detailSource = readFileSync(
  new URL("../../useLedgerDetail.ts", import.meta.url),
  "utf8"
);

describe("ledgerDetailQuery（账本详情深链，#3962）", () => {
  it("tab=transactions 直达交易记录，其余落回持仓", () => {
    expect(ledgerDetailTabFromQuery("transactions")).toBe("transactions");
    expect(ledgerDetailTabFromQuery("holdings")).toBe("holdings");
    expect(ledgerDetailTabFromQuery(undefined)).toBe("holdings");
    expect(ledgerDetailTabFromQuery(["transactions"])).toBe("holdings");
  });

  it("search 只认字符串并去掉首尾空白", () => {
    expect(ledgerDetailSearchFromQuery(" SH113672 ")).toBe("SH113672");
    expect(ledgerDetailSearchFromQuery("")).toBe("");
    expect(ledgerDetailSearchFromQuery(undefined)).toBe("");
    expect(ledgerDetailSearchFromQuery(123)).toBe("");
  });

  it("useLedgerDetail 首次绑定交易列表时也带上深链搜索词并加载交易记录", () => {
    expect(detailSource).toContain("ledgerDetailTabFromQuery(route.query.tab)");
    expect(detailSource).toContain(
      "ledgerDetailSearchFromQuery(route.query.search)"
    );
    expect(detailSource).toContain(
      "if (initialSearch) holdingsSearch.value = initialSearch"
    );
    expect(detailSource).toContain(
      "if (initialSearch) api.transactionsSearch.value = initialSearch"
    );
    expect(detailSource).toContain('if (activeTab.value === "transactions")');
    expect(detailSource).toContain(
      "await transactionsApi.value?.loadTransactions()"
    );
  });
});
