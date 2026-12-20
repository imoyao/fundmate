/**
 * 收益日历「估值 vs 实际」对照（#1752）。
 *
 * 钉三件事：
 * 1. 有 `estimated_pnl` 时，`stateDescription` 带上估值 / 实际 / 差值（读屏也能取到）；
 * 2. 没有 `estimated_pnl` 时不加任何多余文案（那天没有估值行 ⇒ 不补 0、不说「估值 0」）；
 * 3. 只有估值、没有实际值时仍如实给出估值（官方净值还没公布的那天）。
 */
import { describe, expect, it } from "vitest";
import { stateDescription } from "../helpers";

describe("stateDescription · 估值 vs 实际（#1752）", () => {
  it("两者都有值时给出估值 / 实际对照", () => {
    const text = stateDescription("2026-10-13", "updown", 30, 50);
    expect(text).toContain("估值 50 元");
    expect(text).toContain("实际 30 元");
  });

  it("没有 estimated_pnl 时不出现「估值」字样（不补 0）", () => {
    const text = stateDescription("2026-10-13", "updown", 30);
    expect(text).not.toContain("估值");
  });

  it("只有估值（官方净值未公布）时仍给出估值", () => {
    const text = stateDescription("2026-10-14", "updown", null, 50);
    expect(text).toContain("估值 50 元");
  });
});
