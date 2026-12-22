import { describe, expect, it } from "vitest";
import { pickPrefillLedgerId } from "../useManualPageWatchers";

const ledgers = [{ id: 1 }, { id: 20 }];

describe("pickPrefillLedgerId（#3961 对账补记自动选中账本）", () => {
  it("未选账本且预填账本存在时自动选中", () => {
    expect(pickPrefillLedgerId(ledgers, 20, null)).toBe(20);
  });

  it("用户已选账本则不覆盖", () => {
    expect(pickPrefillLedgerId(ledgers, 20, 1)).toBeNull();
  });

  it("预填账本不在当前列表或缺失时不选中", () => {
    expect(pickPrefillLedgerId(ledgers, 99, null)).toBeNull();
    expect(pickPrefillLedgerId(ledgers, null, null)).toBeNull();
  });
});
