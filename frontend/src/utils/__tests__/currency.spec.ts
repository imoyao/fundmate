import { describe, expect, it } from "vitest";
import { currencyLabel } from "@/utils/currency";

describe("currencyLabel：ISO 币种码 → 中文展示名", () => {
  it("常见币种给中文名（CNY 不原样排版给用户）", () => {
    expect(currencyLabel("CNY")).toBe("人民币");
    expect(currencyLabel("HKD")).toBe("港币");
    expect(currencyLabel("USD")).toBe("美元");
  });

  it("大小写 / 首尾空白归一", () => {
    expect(currencyLabel(" cny ")).toBe("人民币");
  });

  it("未知币种原样返回，不猜币种；空值返回空串由调用方降级「—」", () => {
    expect(currencyLabel("XAU")).toBe("XAU");
    expect(currencyLabel(null)).toBe("");
    expect(currencyLabel("  ")).toBe("");
  });
});
