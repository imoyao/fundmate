import { describe, expect, it } from "vitest";
import {
  buildCalibrationPayload,
  calibrationConfirmText,
  calibrationSuccessText,
  validateCalibration,
  type ShareCalibrationForm
} from "../shareCalibrationModel";

const valid = (): ShareCalibrationForm => ({
  quantity: 6533.98,
  avgPrice: 1.61,
  snapshotDate: "2026-08-11"
});

describe("buildCalibrationPayload（按账单校准份额）", () => {
  it("构造 kind=set 载荷，带 ledger_id + symbol 定位，snapshot_date 生效", () => {
    const payload = buildCalibrationPayload({
      form: valid(),
      symbol: "008924",
      ledgerId: 13,
      today: "2026-12-17"
    });
    expect(payload.kind).toBe("set");
    expect(payload.symbol).toBe("008924");
    expect(payload.ledger_id).toBe(13);
    expect(payload.quantity).toBe(6533.98);
    expect(payload.avg_price).toBe(1.61);
    expect(payload.snapshot_date).toBe("2026-08-11");
    expect(payload.reason).toContain("校准");
  });

  it("生效日留空 ⇒ 回落 today，避免锚点日为 undefined", () => {
    const payload = buildCalibrationPayload({
      form: { ...valid(), snapshotDate: "" },
      symbol: "008924",
      ledgerId: 13,
      today: "2026-12-17"
    });
    expect(payload.snapshot_date).toBe("2026-12-17");
  });
});

describe("validateCalibration", () => {
  it("份额/成本/日期齐全 ⇒ 通过", () => {
    expect(validateCalibration(valid())).toEqual([]);
  });

  it("份额为 0 ⇒ 拒绝（清仓应走清仓按钮，不是校准）", () => {
    const errors = validateCalibration({ ...valid(), quantity: 0 });
    expect(errors.some(e => e.includes("清仓"))).toBe(true);
  });

  it("份额为空 ⇒ 拒绝", () => {
    expect(validateCalibration({ ...valid(), quantity: null })).toHaveLength(1);
  });

  it("成本价为 0/空 ⇒ 拒绝（后端 upsert 要求 price>0）", () => {
    expect(validateCalibration({ ...valid(), avgPrice: 0 })).toHaveLength(1);
    expect(validateCalibration({ ...valid(), avgPrice: null })).toHaveLength(1);
  });

  it("生效日为空 ⇒ 拒绝", () => {
    expect(validateCalibration({ ...valid(), snapshotDate: "" })).toHaveLength(
      1
    );
  });
});

describe("校准文案", () => {
  it("确认文案交代改前改后、锚点覆盖、不改流水", () => {
    const text = calibrationConfirmText({
      symbol: "008924",
      quantityNow: 3636.3636,
      quantity: 6533.98,
      avgPrice: 1.61,
      snapshotDate: "2026-08-11"
    });
    expect(text).toContain("3636.3636");
    expect(text).toContain("6533.98");
    expect(text).toContain("锚点");
    expect(text).toContain("不会新增或修改任何交易流水");
  });

  it("成功文案带校准后的份额", () => {
    expect(calibrationSuccessText(6533.98)).toContain("6533.98");
  });
});
