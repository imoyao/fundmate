import { describe, expect, it } from "vitest";

import { ledgerLabel } from "../ledgerLabel";

describe("ledgerLabel", () => {
  it("有账本名时显示名称，不显示 id", () => {
    expect(ledgerLabel("我的支付宝", 12)).toBe("我的支付宝");
  });

  it("名称带空白时先去掉空白再显示", () => {
    expect(ledgerLabel("  我的支付宝  ", 12)).toBe("我的支付宝");
  });

  it("名称缺失才回退到账本 id（含 0 / undefined / null）", () => {
    expect(ledgerLabel("", 12)).toBe("账本 #12");
    expect(ledgerLabel(undefined, 12)).toBe("账本 #12");
    expect(ledgerLabel(null, 0)).toBe("账本 #0");
  });
});
