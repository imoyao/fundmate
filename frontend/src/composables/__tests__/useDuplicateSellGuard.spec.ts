/**
 * 卖出重复录入判据的回归网。
 *
 * 真库场景：162411 有一笔 2026-01-30 的卖出自 2026-11-30 导入起就是孤儿
 * （EXCHANGE:SZ162411 / 132 份 / 0.8280），用户忘了又在录入页记一笔场外卖
 * （OTC:162411 / 132 份 / 1.13）。旧判据「字面量代码 + 单价」两头都漏：代码写法
 * 不同、手填价不同。本网钉住新判据只比账本 / 类型 / 归属日 / 数量。
 */
import { describe, expect, it, vi } from "vitest";
import type { TransactionRecord } from "@/api/transactions";

// 本网只测纯判据；API 模块整体 mock，避免触发 supabase 客户端初始化（本机未配 key）
vi.mock("@/api/transactions", () => ({ getTransactions: vi.fn() }));

import {
  duplicateSellMessage,
  effectiveDayOf,
  matchDuplicateSell,
  type DuplicateSellProbe
} from "../useDuplicateSellGuard";

function row(over: Partial<TransactionRecord> = {}): TransactionRecord {
  return {
    id: 4511,
    ledger_id: 7,
    position_id: null,
    position_name: "华宝油气",
    symbol: "SZ162411",
    type: "sell",
    asset_type: "etf",
    trade_date: "2026-01-30",
    confirm_date: null,
    quantity: 132,
    price: 0.828,
    fee: 0,
    amount: 109.296,
    status: null,
    account_name: "银河证券",
    notes: null,
    source: "import",
    created_at: null,
    ...over
  } as TransactionRecord;
}

const probe: DuplicateSellProbe = {
  ledger_id: 7,
  symbol: "162411", // 场外写法：后端 symbol 过滤已做场内外变体归一
  op_type: "sell",
  quantity: 132,
  confirm_date: null,
  trade_date: "2026-01-30"
};

describe("归属日", () => {
  it("确认日优先，交易日兜底；日期带时分秒时截到日", () => {
    expect(
      effectiveDayOf({
        confirm_date: "2026-01-30T00:00:00",
        trade_date: "2026-01-29"
      })
    ).toBe("2026-01-30");
    expect(
      effectiveDayOf({ confirm_date: null, trade_date: "2026-01-30 10:11:12" })
    ).toBe("2026-01-30");
    expect(effectiveDayOf({ confirm_date: null, trade_date: null })).toBeNull();
  });
});

describe("疑似重复卖出判据", () => {
  it("价格不同仍命中：手填价不进判据（旧代码必败）", () => {
    const hit = matchDuplicateSell(
      [row({ price: 0.7681, symbol: "162411" })],
      probe
    );
    expect(hit?.id).toBe(4511);
    expect(hit?.price).toBe(0.7681);
  });

  it("同账本、同类型、同归属日、同数量即命中", () => {
    expect(matchDuplicateSell([row()], probe)?.id).toBe(4511);
  });

  it("不同账本 / 不同类型 / 不同数量都不命中", () => {
    expect(matchDuplicateSell([row({ ledger_id: 8 })], probe)).toBeNull();
    expect(matchDuplicateSell([row({ type: "buy" })], probe)).toBeNull();
    expect(matchDuplicateSell([row({ quantity: 257 })], probe)).toBeNull();
  });

  it("归属日不同不命中；确认日优先，trade_date 相同也不算", () => {
    expect(
      matchDuplicateSell([row({ trade_date: "2026-02-05" })], probe)
    ).toBeNull();
    expect(
      matchDuplicateSell(
        [row({ trade_date: "2026-01-30", confirm_date: "2026-02-02" })],
        probe
      )
    ).toBeNull();
  });

  it("缺日期 / 缺数量 / 缺账本时不判（避免 0 值把无关流水全算成重复）", () => {
    expect(
      matchDuplicateSell([row()], { ...probe, trade_date: null })
    ).toBeNull();
    expect(matchDuplicateSell([row()], { ...probe, quantity: 0 })).toBeNull();
    expect(
      matchDuplicateSell([row()], { ...probe, ledger_id: null })
    ).toBeNull();
  });

  it("数量按 1e-4 份精度比，浮点误差不漏判", () => {
    expect(matchDuplicateSell([row({ quantity: 132.00001 })], probe)?.id).toBe(
      4511
    );
  });
});

describe("确认框文案", () => {
  it("点名流水 id 与价格，让用户认出那笔已经在库里", () => {
    const hit = matchDuplicateSell([row()], probe)!;
    const text = duplicateSellMessage(hit);
    expect(text).toContain("#4511");
    expect(text).toContain("0.828");
    expect(text).toContain("132");
  });
});
