/**
 * 「本次变更」条的展示模型：数量单位、清仓/新增的说法、现金分项、已实现。
 *
 * 这些是**口径**，不是样式——写错的表现是「预览条说 30 股，同一页的买入表单说
 * 30 张」，界面上看起来都正常。故收成纯函数并由用例钉住。
 */
import { describe, expect, it } from "vitest";
import type { PositionPreview, PositionPreviewTxn } from "@/api/types";
import {
  formatImpactQuantity,
  summarizeImpact,
  unitOf
} from "../impactPreviewModel";

function txn(over: Partial<PositionPreviewTxn> = {}): PositionPreviewTxn {
  return {
    type: "sell",
    derived: false,
    trade_date: "2024-06-04",
    quantity: 30,
    price: 105.902,
    amount: 3177.06,
    fee: 0,
    realized_pnl: -422.94,
    ...over
  };
}

function preview(over: Partial<PositionPreview> = {}): PositionPreview {
  return {
    valid: true,
    op_type: "sell",
    error: null,
    position: {
      id: 500,
      symbol: "SZ128039",
      name: "三力转债",
      asset_type: "bond",
      quantity_before: 30,
      quantity_after: 0,
      avg_price_before: 120,
      avg_price_after: 120,
      cleared: true,
      created: false
    },
    cash: {
      net: 0,
      received: 3177.06,
      paid: 3177.06,
      fee: 0,
      direction: "none"
    },
    realized_pnl: -422.94,
    transactions: [txn(), txn({ type: "buy", derived: true, price: 0 })],
    warnings: [
      { code: "position_cleared", message: "此笔将清空该持仓（30 → 0）" }
    ],
    ...over
  };
}

describe("unitOf：数量单位与买入表单同源", () => {
  it("债券用张、基金用份、股票用股", () => {
    expect(unitOf("bond")).toBe("张");
    expect(unitOf("fund")).toBe("份");
    expect(unitOf("stock")).toBe("股");
  });
});

describe("formatImpactQuantity", () => {
  it("份保留 2 位，股/张取整", () => {
    expect(formatImpactQuantity(1234.5, "份")).toBe("1,234.50");
    expect(formatImpactQuantity(30, "张")).toBe("30");
    expect(formatImpactQuantity(300, "股")).toBe("300");
  });
});

describe("summarizeImpact", () => {
  it("清仓卖出：数量变化 + 到账/支出/净额 + 派生腿 + 告警", () => {
    const s = summarizeImpact(preview());
    expect(s.quantityText).toBe("30 → 0 张");
    expect(s.cashLines).toEqual([
      { label: "到账", amount: 3177.06 },
      { label: "支出", amount: 3177.06 },
      { label: "净额", amount: 0 }
    ]);
    expect(s.realizedPnl).toBe(-422.94);
    expect(s.derivedCount).toBe(1);
    expect(s.warnings).toEqual(["此笔将清空该持仓（30 → 0）"]);
  });

  it("新建买入：说「新增」而不是「0 → 100」", () => {
    const s = summarizeImpact(
      preview({
        op_type: "buy",
        position: {
          id: 501,
          symbol: "SH600519",
          name: "贵州茅台",
          asset_type: "stock",
          quantity_before: 0,
          quantity_after: 100,
          avg_price_before: null,
          avg_price_after: 350,
          cleared: false,
          created: true
        },
        cash: {
          net: -35000,
          received: 0,
          paid: 35000,
          fee: 0,
          direction: "out"
        },
        realized_pnl: null,
        transactions: [txn({ type: "buy", realized_pnl: 0 })],
        warnings: []
      })
    );
    expect(s.quantityText).toBe("新增 100 股");
    expect(s.cashLines).toEqual([{ label: "支出", amount: 35000 }]);
    expect(s.realizedPnl).toBeNull();
  });

  it("分红不改份额：明确说「不变」，而不是只写一个数", () => {
    const s = summarizeImpact(
      preview({
        op_type: "dividend",
        position: {
          id: 502,
          symbol: "SH600519",
          name: "贵州茅台",
          asset_type: "stock",
          quantity_before: 300,
          quantity_after: 300,
          avg_price_before: 10,
          avg_price_after: 10,
          cleared: false,
          created: false
        },
        cash: { net: 60, received: 60, paid: 0, fee: 0, direction: "in" },
        realized_pnl: 60,
        transactions: [
          txn({ type: "dividend", realized_pnl: 60, quantity: 0 })
        ],
        warnings: []
      })
    );
    expect(s.quantityText).toBe("300 股（不变）");
    expect(s.cashLines).toEqual([{ label: "到账", amount: 60 }]);
  });

  it("手续费单列且为负（避免用户把毛额当净额）", () => {
    const s = summarizeImpact(
      preview({
        cash: {
          net: 3172.06,
          received: 3177.06,
          paid: 0,
          fee: 5,
          direction: "in"
        },
        transactions: [txn({ fee: 5 })]
      })
    );
    expect(s.cashLines).toEqual([
      { label: "到账", amount: 3177.06 },
      { label: "手续费", amount: -5 }
    ]);
  });
});
