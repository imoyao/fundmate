/**
 * 错误行补录 → 表单字段映射单测（docs/design/error-row-prefill.md §3.4）。
 *
 * 钉两件事：① 空值不覆盖表单默认值（错误原因正是上游字段不可解析）；
 * ② 买入金额进 buyAmount（份额交给联动反算）、卖出进 quantity（金额由 q×p 派生）。
 */
import { describe, expect, it } from "vitest";
import type { ErrorRowPrefill } from "@/views/asset/investment/mcp-import/components/errorPrefill";
import {
  applyErrorPrefillToBuy,
  applyErrorPrefillToSell
} from "../useErrorPrefillApply";

const data = (patch: Partial<ErrorRowPrefill> = {}): ErrorRowPrefill => ({
  version: 1,
  opName: "基金申购",
  ledgerId: 7,
  symbol: "000001",
  name: "测试基金",
  tradeDate: "2026-12-16",
  quantity: 100,
  price: 1.5,
  amount: 150,
  fee: 2,
  error: "",
  ...patch
});

describe("applyErrorPrefillToBuy", () => {
  it("金额进 buyAmount，份额不硬塞（交给金额⇄份额联动）", () => {
    const form = {
      ledger_id: null as number | null,
      symbol: "",
      name: "",
      trade_date: "2026-12-15",
      fee: 0 as number | undefined,
      buyAmount: undefined as number | undefined,
      price: undefined as number | undefined
    };
    applyErrorPrefillToBuy(form, data());
    expect(form).toMatchObject({
      ledger_id: 7,
      symbol: "000001",
      name: "测试基金",
      trade_date: "2026-12-16",
      fee: 2,
      buyAmount: 150,
      price: 1.5
    });
    expect(form).not.toHaveProperty("shares");
  });

  it("对账补记带出资产类型时写入 form.type（基金不被当股票）", () => {
    const form = {
      ledger_id: null as number | null,
      symbol: "",
      name: "",
      type: "stock" as string | undefined,
      trade_date: "",
      fee: 0 as number | undefined,
      buyAmount: undefined as number | undefined,
      price: undefined as number | undefined
    };
    applyErrorPrefillToBuy(form, data({ assetType: "fund" }));
    expect(form.type).toBe("fund");

    const untouched = {
      ledger_id: null as number | null,
      symbol: "",
      name: "",
      type: "stock" as string | undefined,
      trade_date: "",
      fee: 0 as number | undefined,
      buyAmount: undefined as number | undefined,
      price: undefined as number | undefined
    };
    applyErrorPrefillToBuy(untouched, data());
    expect(untouched.type).toBe("stock");
  });

  it("空字段保留表单默认值（不写空串覆盖）", () => {
    const form = {
      ledger_id: 3,
      symbol: "KEEP",
      name: "保留",
      trade_date: "2026-01-01",
      fee: 1 as number | undefined,
      buyAmount: 9 as number | undefined,
      price: 8 as number | undefined
    };
    applyErrorPrefillToBuy(
      form,
      data({
        ledgerId: null,
        symbol: "",
        name: "",
        tradeDate: "",
        amount: undefined,
        fee: undefined
      })
    );
    expect(form).toMatchObject({
      ledger_id: 3,
      symbol: "KEEP",
      name: "保留",
      trade_date: "2026-01-01",
      fee: 1,
      buyAmount: 9,
      // price 在 data() 里是有效值，仍应回填；这里只验证「空串字段不覆盖」
      price: 1.5
    });
  });
});

describe("applyErrorPrefillToSell", () => {
  it("数量+价格进 form，不写 amount（卖出金额由 q×p 派生）", () => {
    const form = {
      ledger_id: null as number | null,
      symbol: "",
      name: "",
      trade_date: "",
      fee: 0 as number | undefined,
      quantity: undefined as number | undefined,
      price: undefined as number | undefined
    };
    applyErrorPrefillToSell(form, data());
    expect(form).toMatchObject({ quantity: 100, price: 1.5, fee: 2 });
    expect(form).not.toHaveProperty("amount");
  });
});
