import { describe, expect, it } from "vitest";
import type { Position } from "@/api/types";
import { buildBondRedeemPayload, impliedUnitPrice } from "../bondRedeemPayload";

/**
 * 债券兑付载荷的三条不变量（见 `bondRedeemPayload.ts` 文件头）：
 * 金额只取净额、`avg_price` 恒 0、`fee` 恒 0。
 *
 * 这三条一旦被「顺手改成卖出那套」，表现是**账能记上但金额错**：
 * 用户看到「到账 3168、账面 3120」，而界面不会报任何错——所以必须由单测钉住。
 */

/** 三力转债 2024-06-04 的真实形态：持仓 30 张、成本 120 元/张 */
function mkPosition(over: Partial<Position> = {}): Position {
  return {
    id: 500,
    symbol: "SZ128039",
    name: "三力转债",
    market: "CN_A",
    type: "bond",
    quantity: 30,
    avg_price: 120,
    currency: "CNY",
    ledger_id: 12,
    account_name: "华泰证券",
    ...over
  } as unknown as Position;
}

function mkInput(
  over: Partial<Parameters<typeof buildBondRedeemPayload>[0]> = {}
) {
  return {
    position: mkPosition(),
    quantity: 30,
    netAmount: 3120,
    tradeDate: "2024-06-04",
    notes: "债券到期兑付",
    ...over
  };
}

describe("buildBondRedeemPayload：金额口径", () => {
  it("net_amount 原样透传，**不**做 价格 × 数量", () => {
    const body = buildBondRedeemPayload(mkInput({ netAmount: 3168 }));
    // 3168 = 30 × 105.6（税后兑付价）；若按持仓成本 120 × 30 = 3600 就是错的
    expect(body.net_amount).toBe(3168);
    expect(body.quantity).toBe(30);
  });

  it("avg_price 恒为 0：表示「单价未知，按净额 ÷ 张数反算」，不能填猜出来的价格", () => {
    const body = buildBondRedeemPayload(mkInput());
    expect(body.avg_price).toBe(0);
  });

  it("fee 恒为 0：net_amount 已是扣费后净额，再减一次是双扣", () => {
    const body = buildBondRedeemPayload(mkInput());
    expect(body.fee).toBe(0);
  });

  it("104 元/张这种「不在当日撮合区间」的价格不需要传，也不该传", () => {
    // 2024-06-04 三力转债撮合区间 105.878 ~ 105.915，兑付按面值 100 + 补偿 4 = 104
    // 传 avg_price=104 会被区间校验拦（若 op_type 被误判成 sell）；本通道 op_type 是
    // bond_redeem，不在 PRICE_RANGE_OP_TYPES 白名单里，故根本不会进那条链。
    const body = buildBondRedeemPayload(mkInput({ netAmount: 3120 }));
    expect(body.op_type).toBe("bond_redeem");
    expect(body.avg_price).not.toBe(104);
  });
});

describe("buildBondRedeemPayload：身份与归属", () => {
  it("兑付子类型默认 maturity，显式传强赎/回售时原样透传", () => {
    expect(buildBondRedeemPayload(mkInput()).redeem_kind).toBe("maturity");
    expect(
      buildBondRedeemPayload(mkInput({ redeemKind: "force_redeem" }))
        .redeem_kind
    ).toBe("force_redeem");
    expect(
      buildBondRedeemPayload(mkInput({ redeemKind: "put" })).redeem_kind
    ).toBe("put");
  });

  it("op_type 与 position_id 都指向「对这一行持仓清零」", () => {
    const body = buildBondRedeemPayload(mkInput());
    expect(body.op_type).toBe("bond_redeem");
    expect(body.position_id).toBe(500);
  });

  it("身份键从持仓取，不接受外部另传", () => {
    const body = buildBondRedeemPayload(mkInput());
    expect(body.symbol).toBe("SZ128039");
    expect(body.type).toBe("bond");
    expect(body.market).toBe("CN_A");
  });

  it("账户缺省读持仓上的；显式传 ledgerId / ledgerName 时以显式为准", () => {
    expect(buildBondRedeemPayload(mkInput()).ledger_id).toBe(12);
    const over = buildBondRedeemPayload(
      mkInput({ ledgerId: 99, ledgerName: "中信证券" })
    );
    expect(over.ledger_id).toBe(99);
    expect(over.account_name).toBe("中信证券");
  });

  it("confirm_date 缺省与交易日同（兑付通常 T+0 到账）", () => {
    const body = buildBondRedeemPayload(mkInput());
    expect(body.confirm_date).toBe("2024-06-04");
    expect(body.trade_date).toBe("2024-06-04");
  });

  it("显式传 confirmDate 时不覆盖", () => {
    const body = buildBondRedeemPayload(mkInput({ confirmDate: "2024-06-05" }));
    expect(body.confirm_date).toBe("2024-06-05");
  });
});

describe("impliedUnitPrice：折算单价（仅核对，不进请求体）", () => {
  it("净额 ÷ 张数", () => {
    expect(impliedUnitPrice(30, 3120)).toBeCloseTo(104, 10);
    expect(impliedUnitPrice(30, 3168)).toBeCloseTo(105.6, 10);
  });

  it("张数或净额非正时返回 null（界面显示 --）", () => {
    expect(impliedUnitPrice(0, 3120)).toBeNull();
    expect(impliedUnitPrice(30, 0)).toBeNull();
    expect(impliedUnitPrice(undefined, undefined)).toBeNull();
  });
});
