/**
 * 编辑交易弹窗的纯口径（#980 拆分时抽出）。
 *
 * 重点盯：反算的「不写回」语义（返回 null 而不是 0）、金额的正反算精度、
 * 资产类型的四级兜底、以及关闭后空表单与打开快照的结构一致性
 * （两者结构不同会让 `useFormDirty` 的 JSON 基线对不上）。
 */
import { describe, expect, it, vi } from "vitest";
import {
  allowsNegativeAmount,
  blankForm,
  buildUpdatePayload,
  formSnapshotOf,
  isFundAssetType,
  isStockAssetType,
  quantityMeta,
  recalcAmount,
  recalcShares,
  reloadAfterDividendEdit,
  resolveAssetType,
  tradeDateOriginOf
} from "../transactionEditModel";

describe("allowsNegativeAmount", () => {
  it("红利税按类型识别负值（表格取正展示，库里是负数）", () => {
    expect(allowsNegativeAmount({ type: "dividend_tax", amount: -3.8 })).toBe(
      true
    );
    expect(
      allowsNegativeAmount({ txn_type: "dividend_tax", amount: -3.8 })
    ).toBe(true);
  });

  it("历史脏数据即使用其它类型也按原值识别", () => {
    expect(allowsNegativeAmount({ type: "sell", amount: -1 })).toBe(true);
  });

  it("正常买入与零值不给负值权限", () => {
    expect(allowsNegativeAmount({ type: "buy", amount: 100 })).toBe(false);
    expect(allowsNegativeAmount({ type: "dividend_tax", amount: 0 })).toBe(
      true
    );
    expect(allowsNegativeAmount({})).toBe(false);
  });
});

describe("resolveAssetType", () => {
  it("外部传入优先于记录里的任何字段", () => {
    expect(resolveAssetType({ asset_type: "fund", type: "buy" }, "stock")).toBe(
      "stock"
    );
  });

  it("按 asset_type → type → security_type → position_type 逐级兜底", () => {
    expect(resolveAssetType({ asset_type: "fund", type: "buy" })).toBe("fund");
    expect(resolveAssetType({ type: "stock" })).toBe("stock");
    expect(resolveAssetType({ security_type: "bond" })).toBe("bond");
    expect(resolveAssetType({ position_type: "crypto" })).toBe("crypto");
  });

  it("空对象 / null 都给出空串（不是 undefined，模板里要能直接比较）", () => {
    expect(resolveAssetType(null)).toBe("");
    expect(resolveAssetType({})).toBe("");
    expect(resolveAssetType({ asset_type: "" }, "")).toBe("");
  });
});

describe("isFundAssetType / isStockAssetType", () => {
  it("基金类含货币基金", () => {
    expect(isFundAssetType("fund")).toBe(true);
    expect(isFundAssetType("money_fund")).toBe(true);
    expect(isFundAssetType("stock")).toBe(false);
  });

  it("证券类四种", () => {
    for (const t of ["stock", "etf", "bond", "convertible"]) {
      expect(isStockAssetType(t)).toBe(true);
    }
    expect(isStockAssetType("fund")).toBe(false);
    expect(isStockAssetType("crypto")).toBe(false);
  });
});

describe("quantityMeta", () => {
  it("基金 4 位小数、步进 0.0001；其余整数股", () => {
    expect(quantityMeta("fund")).toEqual({ precision: 4, step: 0.0001 });
    expect(quantityMeta("money_fund")).toEqual({
      precision: 4,
      step: 0.0001
    });
    expect(quantityMeta("stock")).toEqual({ precision: 0, step: 1 });
    expect(quantityMeta("")).toEqual({ precision: 0, step: 1 });
  });
});

describe("recalcShares（金额 → 份额）", () => {
  it("(amount - fee) / nav，保留 4 位小数", () => {
    expect(recalcShares(1000, 2, 0)).toBe(500);
    expect(recalcShares(1000, 2, 10)).toBe(495);
    expect(recalcShares(1000, 3.3333, 0)).toBe(300.003);
  });

  it("净值为 0 或负数时返回 null（不能除零，也不能给出负份额）", () => {
    expect(recalcShares(1000, 0, 0)).toBeNull();
    expect(recalcShares(1000, -1, 0)).toBeNull();
  });

  it("金额或净值为空时返回 null —— 表示「不写回」，而不是把份额清成 0", () => {
    expect(recalcShares(null, 2, 0)).toBeNull();
    expect(recalcShares(1000, null, 0)).toBeNull();
    expect(recalcShares(undefined, undefined, undefined)).toBeNull();
  });

  it("金额为负不反算（手输错值时不要把份额带偏）", () => {
    expect(recalcShares(-1, 2, 0)).toBeNull();
  });

  it("金额为 0 是合法输入，反算出 0 份额", () => {
    expect(recalcShares(0, 2, 0)).toBe(0);
  });

  it("fee 缺省按 0 计", () => {
    expect(recalcShares(1000, 2, undefined)).toBe(500);
    expect(recalcShares(1000, 2, null)).toBe(500);
  });
});

describe("recalcAmount（数量 → 金额）", () => {
  // 阶段 0 口径修正：amount 是**成交毛额**（数量 × 单价），手续费单列在 fee。
  // 旧实现 `qty*price+fee` 只在 fee=0 时与后端一致；费用可填之后会把成交额写虚增。
  it("qty * price（毛额），保留 2 位小数", () => {
    expect(recalcAmount(100, 1.23)).toBe(123);
    expect(recalcAmount(100, 2)).toBe(200);
  });

  it("浮点误差被抹平（0.1 × 3 不出现 0.30000000000000004）", () => {
    expect(recalcAmount(3, 0.1)).toBe(0.3);
  });

  it("数量或单价为空时返回 null（不写回）", () => {
    expect(recalcAmount(null, 2)).toBeNull();
    expect(recalcAmount(100, null)).toBeNull();
  });

  it("负数不计算", () => {
    expect(recalcAmount(-1, 2)).toBeNull();
    expect(recalcAmount(100, -2)).toBeNull();
  });

  it("数量为 0 时金额为 0（费用不进 amount）", () => {
    expect(recalcAmount(0, 2)).toBe(0);
  });
});

describe("formSnapshotOf / blankForm", () => {
  it("快照逐字段对齐记录，空日期转 null、notes 转空串", () => {
    expect(
      formSnapshotOf({
        quantity: 100,
        price: 2,
        amount: 200,
        fee: 0,
        trade_date: "2026-03-10",
        confirm_date: "",
        notes: undefined
      })
    ).toEqual({
      quantity: 100,
      price: 2,
      amount: 200,
      fee: 0,
      trade_date: "2026-03-10",
      confirm_date: null,
      notes: "",
      dividend_mode: null
    });
  });

  it("记录缺字段时补 null（不留下 undefined，否则脏基线的 JSON 少 key）", () => {
    const snap = formSnapshotOf({});
    expect(Object.keys(snap).sort()).toEqual(Object.keys(blankForm()).sort());
    expect(snap).toEqual(blankForm());
  });

  // 2026-11-13：库里 2673 条流水有 1483 条 trade_date 为空、confirm_date 有值。
  // 只取 trade_date 的旧写法会让日期框空着，用户改个备注也被迫编一个日期。
  it("trade_date 为空时日期框回落到 confirm_date", () => {
    const snap = formSnapshotOf({
      trade_date: null,
      confirm_date: "2026-05-14",
      notes: "追加买入"
    });
    expect(snap.trade_date).toBe("2026-05-14");
    // confirm_date 原样保留：写回时它是真值，不能被回落值顶掉
    expect(snap.confirm_date).toBe("2026-05-14");
  });

  // 再投条款存在配对 buy 上；分红行自身的 quantity / price 已归零。
  it("再投分红从 reinvest_nav / reinvest_shares 回显，而不是行上的 0", () => {
    const snap = formSnapshotOf({
      txn_type: "dividend",
      dividend_mode: "reinvest",
      quantity: 0,
      price: 0,
      reinvest_nav: 1.679,
      reinvest_shares: 707.79,
      amount: 1188.38
    });
    expect(snap.dividend_mode).toBe("reinvest");
    expect(snap.price).toBe(1.679);
    expect(snap.quantity).toBe(707.79);
  });

  it("现金分红保留行上的原值：切到再投时可直接复用（013142 旧数据）", () => {
    const snap = formSnapshotOf({
      txn_type: "dividend",
      dividend_mode: "cash",
      quantity: 707.79,
      price: 1.679,
      amount: 1188.38
    });
    expect(snap.dividend_mode).toBe("cash");
    expect(snap.price).toBe(1.679);
    expect(snap.quantity).toBe(707.79);
  });

  it("trade_date 与 confirm_date 都在时优先 trade_date（T+1 的 20 条不能错一天）", () => {
    const snap = formSnapshotOf({
      trade_date: "2026-06-03",
      confirm_date: "2026-06-04"
    });
    expect(snap.trade_date).toBe("2026-06-03");
    expect(snap.confirm_date).toBe("2026-06-04");
  });

  it("传入 null 也给全字段快照", () => {
    expect(formSnapshotOf(null)).toEqual(blankForm());
  });

  it("每次返回新对象，改一个不影响另一个", () => {
    const a = blankForm();
    const b = blankForm();
    a.notes = "改过";
    expect(b.notes).toBe("");
  });
});

describe("buildUpdatePayload", () => {
  it("只提交 7 个可编辑字段", () => {
    const payload = buildUpdatePayload({
      quantity: 100,
      price: 2,
      amount: 200,
      fee: 1,
      trade_date: "2026-03-10",
      confirm_date: "2026-03-11",
      notes: "备注",
      dividend_mode: null
    });
    expect(payload).toEqual({
      quantity: 100,
      price: 2,
      amount: 200,
      fee: 1,
      trade_date: "2026-03-10",
      confirm_date: "2026-03-11",
      notes: "备注"
    });
    // 交易 id / ledger_id 走 URL，不进 body
    expect(payload).not.toHaveProperty("id");
    expect(payload).not.toHaveProperty("ledger_id");
  });

  it("空日期转 null（后端按 null 表示「未确认」）", () => {
    const payload = buildUpdatePayload({
      ...blankForm(),
      trade_date: "",
      confirm_date: ""
    });
    expect(payload.trade_date).toBeNull();
    expect(payload.confirm_date).toBeNull();
  });

  // 日期框回落到确认日、用户又没动过时：送 null 让后端 no-op，而不是把确认日
  // 当成交日写进去（`ledger_write_service` 对 trade_date=null 不赋值）。
  it("writeTradeDate=false 时不写 trade_date，confirm_date 照旧送", () => {
    const payload = buildUpdatePayload(
      {
        ...blankForm(),
        trade_date: "2026-05-14",
        confirm_date: "2026-05-14",
        notes: "只改了备注"
      },
      { writeTradeDate: false }
    );
    expect(payload.trade_date).toBeNull();
    expect(payload.confirm_date).toBe("2026-05-14");
    expect(payload.notes).toBe("只改了备注");
  });

  it("默认（未传 options）照旧写 trade_date——用户真改过日期时走这条", () => {
    const payload = buildUpdatePayload({
      ...blankForm(),
      trade_date: "2026-06-01",
      confirm_date: "2026-06-02"
    });
    expect(payload.trade_date).toBe("2026-06-01");
  });

  // 分红行的份额 / 净值不在这一行上（再投时在配对 buy 上，现金时没有意义），
  // 写回会把「隐藏字段」当成用户输入。
  it("分红行不写 quantity / price / fee", () => {
    const payload = buildUpdatePayload(
      {
        ...blankForm(),
        quantity: 707.79,
        price: 1.679,
        amount: 1188.38,
        fee: 0,
        dividend_mode: "cash"
      },
      { isDividend: true, dividendModeChanged: false }
    );
    expect(payload).toMatchObject({ amount: 1188.38 });
    expect(payload).not.toHaveProperty("quantity");
    expect(payload).not.toHaveProperty("price");
    expect(payload).not.toHaveProperty("fee");
    expect(payload).not.toHaveProperty("dividend_mode");
  });

  it("现金分红只有用户真的切换过才送 dividend_mode（避免缓存缺字段时误删配对）", () => {
    const payload = buildUpdatePayload(
      { ...blankForm(), amount: 100, dividend_mode: "cash" },
      { isDividend: true, dividendModeChanged: true }
    );
    expect(payload.dividend_mode).toBe("cash");
  });

  it("红利再投送 dividend_mode + reinvest_nav / reinvest_shares", () => {
    const payload = buildUpdatePayload(
      {
        ...blankForm(),
        quantity: 707.79,
        price: 1.679,
        amount: 1188.38,
        dividend_mode: "reinvest"
      },
      { isDividend: true, dividendModeChanged: true }
    );
    expect(payload.dividend_mode).toBe("reinvest");
    expect(payload.reinvest_nav).toBe(1.679);
    expect(payload.reinvest_shares).toBe(707.79);
    expect(payload).not.toHaveProperty("quantity");
    expect(payload).not.toHaveProperty("price");
  });
});

describe("tradeDateOriginOf", () => {
  it("有成交日就是 trade（即便确认日不同，T+1 也不能顶掉它）", () => {
    expect(
      tradeDateOriginOf({
        trade_date: "2026-06-03",
        confirm_date: "2026-06-04"
      })
    ).toBe("trade");
  });

  it("只有确认日时回落为 confirm", () => {
    expect(
      tradeDateOriginOf({ trade_date: null, confirm_date: "2026-05-14" })
    ).toBe("confirm");
  });

  it("两个都没有时为 none（用户必须自己选日期）", () => {
    expect(tradeDateOriginOf({})).toBe("none");
    expect(tradeDateOriginOf({ trade_date: "", confirm_date: "" })).toBe(
      "none"
    );
  });
});

describe("reloadAfterDividendEdit", () => {
  const flush = () => new Promise(resolve => setTimeout(resolve, 0));

  it("分红行 ⇒ 调 reload，完成后再 notify；返回 true", async () => {
    const reload = vi.fn().mockResolvedValue(undefined);
    const notify = vi.fn();
    expect(
      reloadAfterDividendEdit({ dividend_mode: "cash" }, reload, notify)
    ).toBe(true);
    await flush();
    expect(reload).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledTimes(1);
  });

  it("非分红行 ⇒ 不 reload、不 notify；返回 false", async () => {
    const reload = vi.fn();
    const notify = vi.fn();
    expect(reloadAfterDividendEdit({}, reload, notify)).toBe(false);
    await flush();
    expect(reload).not.toHaveBeenCalled();
    expect(notify).not.toHaveBeenCalled();
  });
});
