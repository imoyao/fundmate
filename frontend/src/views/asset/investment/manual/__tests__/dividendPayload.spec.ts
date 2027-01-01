import { describe, expect, it } from "vitest";
import type { Position } from "@/api/types";
import {
  buildDividendBody,
  buildDividendPreviewPayload,
  createDividendFormDefaults,
  type DividendFormModel,
  type DividendMode,
  type DividendPayloadInput
} from "../dividendPayload";

/**
 * 分红类载荷单测（从 `DividendForm.vue` 拆出时新增）。
 *
 * 三种模式各自只该填一个字段，填错就会记成另一个业务动作：
 * split 用 `quantity`、dividend 用 `dividend_amount`、dividend_reinvest 两者
 * 都带（份额还得算出来）。这类错「账能记上、数字不对、界面不报错」，必须钉住。
 */

function mkPosition(over: Partial<Position> = {}): Position {
  return {
    id: 700,
    symbol: "110011",
    name: "易方达中小盘混合",
    market: "CN_A",
    type: "fund",
    quantity: 1000,
    avg_price: 3.2,
    currency: "CNY",
    ledger_id: 12,
    account_name: "天天基金",
    ...over
  } as unknown as Position;
}

function mkForm(over: Partial<DividendFormModel> = {}): DividendFormModel {
  return {
    ...createDividendFormDefaults(),
    positionId: 700,
    trade_date: "2026-10-23",
    ...over
  };
}

function mkInput(
  over: Partial<DividendPayloadInput> = {}
): DividendPayloadInput {
  return {
    mode: "dividend",
    position: mkPosition(),
    form: mkForm({ dividendAmount: 120 }),
    confirmDate: "2026-10-24",
    ledgerId: 12,
    accountName: "天天基金",
    ...over
  };
}

describe("buildDividendBody：三种模式的字段分叉", () => {
  it("现金分红只带 dividend_amount，不带 quantity / nav（份额不变）", () => {
    const body = buildDividendBody(mkInput());
    expect(body?.op_type).toBe("dividend");
    expect(body?.dividend_amount).toBe(120);
    expect(body?.quantity).toBeUndefined();
    expect(body?.nav).toBeUndefined();
  });

  it("红利再投：金额 + 净值都在，份额按「金额 ÷ 净值」算", () => {
    const body = buildDividendBody(
      mkInput({
        mode: "dividend_reinvest",
        form: mkForm({ dividendAmount: 320, nav: 3.2 })
      })
    );
    expect(body?.dividend_amount).toBe(320);
    expect(body?.nav).toBe(3.2);
    expect(body?.quantity).toBeCloseTo(100, 6);
  });

  it("送股拆分：quantity 是增加的份额，金额与净值都不出现", () => {
    const body = buildDividendBody(
      mkInput({
        mode: "split",
        position: mkPosition({ type: "stock" }),
        form: mkForm({ splitQuantity: 200 })
      })
    );
    expect(body?.op_type).toBe("split");
    expect(body?.quantity).toBe(200);
    expect(body?.dividend_amount).toBeUndefined();
  });

  it("红利税补扣：只带正数 amount（后端落负值扣税流水），不带 quantity / nav", () => {
    const body = buildDividendBody(
      mkInput({
        mode: "dividend_tax",
        position: mkPosition({ type: "stock" }),
        form: mkForm({ dividendAmount: 25 })
      })
    );
    expect(body?.op_type).toBe("dividend_tax");
    expect(body?.position_id).toBe(700);
    expect(body?.amount).toBe(25);
    expect(body?.quantity).toBeUndefined();
    expect(body?.nav).toBeUndefined();
    expect(body?.dividend_amount).toBeUndefined();
  });

  it("缺持仓或缺交易日 → null（半成品不发出去）", () => {
    expect(buildDividendBody(mkInput({ position: null }))).toBeNull();
    expect(
      buildDividendBody(mkInput({ form: mkForm({ trade_date: "" }) }))
    ).toBeNull();
  });

  it("确认日：基金取传入值，非基金一律等于交易日", () => {
    expect(buildDividendBody(mkInput())?.confirm_date).toBe("2026-10-24");
    const stock = buildDividendBody(
      mkInput({ position: mkPosition({ type: "stock" }) })
    );
    expect(stock?.confirm_date).toBe("2026-10-23");
  });

  it("基金确认日为空串时回落交易日（不提交空确认日）", () => {
    expect(
      buildDividendBody(mkInput({ confirmDate: "  " }))?.confirm_date
    ).toBe("2026-10-23");
  });

  it("fee 恒 0（分红到账与送股都不产生费用）、allocation 固定 null", () => {
    const body = buildDividendBody(mkInput());
    expect(body?.fee).toBe(0);
    expect(body?.allocation).toBeNull();
  });
});

describe("buildDividendPreviewPayload：本模式必填项没填就不发请求", () => {
  it.each<[DividendMode, Partial<DividendFormModel>]>([
    ["dividend", { dividendAmount: undefined }],
    ["dividend_tax", { dividendAmount: undefined }],
    ["dividend_reinvest", { dividendAmount: 320, nav: undefined }],
    ["split", { splitQuantity: undefined }]
  ])("%s 模式缺字段时返回 null", (mode, formOver) => {
    expect(
      buildDividendPreviewPayload(mkInput({ mode, form: mkForm(formOver) }))
    ).toBeNull();
  });

  it("字段齐了就与提交同一份 body（预览与落库不分叉）", () => {
    const input = mkInput();
    expect(buildDividendPreviewPayload(input)).toEqual(
      buildDividendBody(input) as unknown as ReturnType<
        typeof buildDividendPreviewPayload
      >
    );
  });
});
