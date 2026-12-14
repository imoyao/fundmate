import { describe, expect, it } from "vitest";
import { isRowBlocked } from "../previewPredicates";
import type { PreviewRow } from "../previewRow";

function row(overrides: Partial<PreviewRow> = {}): PreviewRow {
  return {
    _rowKey: `row_${Math.random().toString(36).slice(2)}`,
    name: "光大理财阳光碧悦活1号",
    symbol: "Z7001",
    type: "bank_wealth",
    trade_date: "2026-06-10",
    amount: 10000,
    // balance 品类份额恒 0
    quantity: 0,
    price: 0,
    ...overrides
  } as unknown as PreviewRow;
}

describe("isRowBlocked：balance 品类不要求数量价格齐全", () => {
  it("bank_wealth 无份额无价格：不拦（市值靠金额）", () => {
    expect(isRowBlocked(row())).toBe(false);
  });

  it("反向判据：同样缺份额的 fund 仍被拦", () => {
    expect(isRowBlocked(row({ type: "fund", symbol: "001631" }))).toBe(true);
  });

  it("bank_wealth 有 error 仍归问题行（豁免只针对缺字段，不掩盖错误）", () => {
    expect(isRowBlocked(row({ error: "解析失败" }))).toBe(false);
  });

  it("#3647 portfolio 无份额无价格：不拦（组合按余额记账）", () => {
    expect(isRowBlocked(row({ type: "portfolio", symbol: "LCT-90后浪" }))).toBe(
      false
    );
  });
});
