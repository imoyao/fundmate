import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 补码唯一实现（codeBinding）的不变量。
 *
 * 两条纪律钉在这里：
 * 1. **一次只补同一产品**——多产品账单在同一个输入框里填一个代码，会把几十个
 *    产品绑成同一只基金（理财通 / 支付宝的真实形状）；
 * 2. **写码必须作废指纹**（`hash_stale`），只标记真正变了值的行。
 */

vi.mock("@/composables/useNavCache", () => ({
  navCache: { getNavs: vi.fn() }
}));

import { navCache } from "@/composables/useNavCache";
import {
  bulkCodeRejectMessage,
  canBulkFillSingleCode,
  fillNavForRows,
  missingFundGroupsOf,
  productNamesOf,
  restoreCodeBinding,
  setRowsCode,
  setRowsProductType,
  snapshotCodeBinding
} from "../codeBinding";
import type { PreviewRow } from "../previewRow";

function row(overrides: Partial<PreviewRow> = {}): PreviewRow {
  return {
    _rowKey: `row_${Math.random().toString(36).slice(2)}`,
    name: "国泰国证食品饮料行业指数A",
    symbol: "",
    type: "fund",
    trade_date: "2026-06-10",
    amount: 3000,
    quantity: 0,
    price: 0,
    ...overrides
  } as unknown as PreviewRow;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("批量补码的范围判据", () => {
  it("同名多行可以一次补码（交割单 / 同一产品分多笔）", () => {
    const scope = canBulkFillSingleCode([row(), row()]);
    expect(scope.ok).toBe(true);
    expect(scope.names).toEqual(["国泰国证食品饮料行业指数A"]);
  });

  it("不同产品名一律拒绝（防 62 个产品绑成同一只基金）", () => {
    const scope = canBulkFillSingleCode([
      row({ name: "国泰国证食品饮料行业指数A" }),
      row({ name: "宏利消费红利指数A" })
    ]);
    expect(scope.ok).toBe(false);
    expect(scope.names).toEqual([
      "国泰国证食品饮料行业指数A",
      "宏利消费红利指数A"
    ]);
  });

  it("产品名去重、去空白；空名称自成一组", () => {
    expect(
      productNamesOf([
        row({ name: " A " }),
        row({ name: "A" }),
        row({ name: "" })
      ])
    ).toEqual(["A", ""]);
  });

  it("拒绝文案说清产品数，并指向按名分组的入口", () => {
    const message = bulkCodeRejectMessage(["甲", "乙", "丙", "丁", "戊"]);
    expect(message).toContain("5 个不同产品");
    expect(message).toContain("甲、乙、丙 等 5 个");
    expect(message).toContain("匹配基金代码");
  });
});

describe("匹配抽屉的候选清单", () => {
  it("UNKNOWN 与空串同为缺码，按基金名分组（回归 #3614）", () => {
    const groups = missingFundGroupsOf([
      row({ name: "宏利消费红利", symbol: "UNKNOWN" }),
      row({ name: "宏利消费红利", symbol: "" }),
      row({ name: "汇添富科技创新", symbol: "UNKNOWN" }),
      row({ name: "已有代码", symbol: "000356" }),
      row({ name: "股票缺码", symbol: "UNKNOWN", type: "stock" })
    ]);
    expect(groups).toEqual([
      { name: "宏利消费红利", count: 2 },
      { name: "汇添富科技创新", count: 1 }
    ]);
  });

  it("反向探针：只认空串的旧口径会漏掉 UNKNOWN（证明本用例非恒真）", () => {
    const rows = [
      row({ name: "宏利消费红利", symbol: "UNKNOWN" }),
      row({ name: "宏利消费红利", symbol: "" })
    ];
    const legacy = rows.filter(r => !r.symbol);
    expect(legacy).toHaveLength(1);
    expect(missingFundGroupsOf(rows)).toEqual([
      { name: "宏利消费红利", count: 2 }
    ]);
  });
});

describe("写码 = 改 symbol + 作废指纹", () => {
  it("给所有目标行写码，并标记 hash_stale", () => {
    const rows = [row(), row({ name: "宏利消费红利指数A" })];

    expect(setRowsCode(rows, " 001631 ")).toBe(2);

    expect(rows.map(r => r.symbol)).toEqual(["001631", "001631"]);
    expect(rows.every(r => r.hash_stale === true)).toBe(true);
  });

  it("值没变的行不算改动、也不标脏", () => {
    const rows = [row({ symbol: "001631" }), row({ symbol: "" })];

    expect(setRowsCode(rows, "001631")).toBe(1);

    expect(rows[0].hash_stale).toBeUndefined();
    expect(rows[1].hash_stale).toBe(true);
  });

  it("清码（空串）同样是改身份键", () => {
    const rows = [row({ symbol: "001631" })];

    expect(setRowsCode(rows, "")).toBe(1);

    expect(rows[0].symbol).toBe("");
    expect(rows[0].hash_stale).toBe(true);
  });
});

describe("品类改写 = 改 type + 作废指纹（银行理财导入分流）", () => {
  it("选中银行理财候选：同名行 type 改 bank_wealth 并标脏", () => {
    const rows = [row(), row({ name: "光大理财阳光碧悦活1号" })];

    expect(setRowsProductType(rows, "bank_wealth")).toBe(2);

    expect(rows.every(r => r.type === "bank_wealth")).toBe(true);
    expect(rows.every(r => r.hash_stale === true)).toBe(true);
  });

  it("反向判据：type 已是目标值时不改动、不标脏", () => {
    const rows = [row({ type: "bank_wealth" }), row({ type: "fund" })];

    expect(setRowsProductType(rows, "bank_wealth")).toBe(1);

    expect(rows[0].hash_stale).toBeUndefined();
    expect(rows[1].type).toBe("bank_wealth");
  });

  it("清码后复原 fund：回到待匹配初始态", () => {
    const rows = [row({ type: "bank_wealth", symbol: "Z7001" })];

    setRowsProductType(rows, "fund");

    expect(rows[0].type).toBe("fund");
    expect(rows[0].hash_stale).toBe(true);
  });
});

describe("撤回匹配 = 回到补码之前（不是清成空串）", () => {
  it("原本是 UNKNOWN 的行撤回后仍是 UNKNOWN", () => {
    const target = row({ symbol: "UNKNOWN" });
    const snap = snapshotCodeBinding([target]);

    setRowsCode([target], "000356");
    expect(target.symbol).toBe("000356");

    expect(restoreCodeBinding([target], snap)).toBe(1);
    expect(target.symbol).toBe("UNKNOWN");
    expect(target.hash_stale).toBe(true);
  });

  it("品类一起还原：银行理财候选撤回后回到 fund", () => {
    const target = row({ symbol: "UNKNOWN", type: "fund" });
    const snap = snapshotCodeBinding([target]);

    setRowsCode([target], "Z7001");
    setRowsProductType([target], "bank_wealth");

    restoreCodeBinding([target], snap);
    expect(target.symbol).toBe("UNKNOWN");
    expect(target.type).toBe("fund");
  });

  it("不在快照里的行一个都不碰（同名行原本就带码）", () => {
    const matched = row({ symbol: "UNKNOWN" });
    const untouched = row({ symbol: "110011" });
    const snap = snapshotCodeBinding([matched]);

    setRowsCode([matched], "000356");
    // 传「同名全部行」进来：手工补过码的那行不在快照里，不能被顺手改掉
    expect(restoreCodeBinding([matched, untouched], snap)).toBe(1);

    expect(matched.symbol).toBe("UNKNOWN");
    expect(untouched.symbol).toBe("110011");
    expect(untouched.hash_stale).toBeUndefined();
  });

  it("反向探针：旧的「清成空串」会丢掉 UNKNOWN 这个原值（证明本用例非恒真）", () => {
    const target = row({ symbol: "UNKNOWN" });
    const snap = snapshotCodeBinding([target]);

    setRowsCode([target], "000356");
    // 旧实现就是这一句：清成空串
    setRowsCode([target], "");

    expect(target.symbol).toBe("");
    expect(target.symbol).not.toBe(snap[0].symbol);
  });
});

describe("补码后按交易日回填净值 / 份额", () => {
  it("缺价格的行按金额 ÷ 净值补份额", async () => {
    vi.mocked(navCache.getNavs).mockResolvedValue({ "001631": 2 });
    const target = row({ symbol: "001631", amount: 100 });

    await fillNavForRows([target]);

    expect(navCache.getNavs).toHaveBeenCalledWith(["001631"], "2026-06-10");
    expect(target.price).toBe(2);
    expect(target.quantity).toBe(50);
    expect(target.is_calculated).toBe(true);
  });

  it("取不到净值时归零并标 _dataMissing（不留看起来合理的错数）", async () => {
    vi.mocked(navCache.getNavs).mockResolvedValue({});
    const target = row({ symbol: "001631" });

    await fillNavForRows([target]);

    expect(target.price).toBe(0);
    expect(target.is_calculated).toBe(false);
    expect(target._dataMissing).toBe(true);
  });

  it("没有金额 / 非基金 / 已有价格的行不去请求净值", async () => {
    await fillNavForRows([
      row({ symbol: "001631", amount: 0 }),
      row({ symbol: "600000", type: "stock" }),
      row({ symbol: "001631", price: 1.5, quantity: 100 })
    ]);

    expect(navCache.getNavs).not.toHaveBeenCalled();
  });

  it("净值请求异常时静默失败，不影响已写入的代码", async () => {
    vi.mocked(navCache.getNavs).mockRejectedValue(new Error("boom"));
    const target = row({ symbol: "001631" });

    await expect(fillNavForRows([target])).resolves.toBeUndefined();

    expect(target.symbol).toBe("001631");
    expect(target.price).toBe(0);
  });
});
