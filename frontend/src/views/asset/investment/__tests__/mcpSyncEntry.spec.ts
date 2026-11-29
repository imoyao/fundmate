import { describe, expect, it } from "vitest";

import { entryToQuery, parseReconcileEntry } from "../mcpSyncEntry";

const OK = {
  provider: "tzzb",
  group: "stock",
  account: "acc-1",
  ledger: "12",
  name: "股票账户"
};

describe("parseReconcileEntry", () => {
  it("参数齐全时原样解出", () => {
    expect(parseReconcileEntry(OK)).toEqual({
      provider: "tzzb",
      account: { group: "stock", id: "acc-1" },
      accountName: "股票账户",
      ledgerId: 12
    });
  });

  it("缺 provider / 账户组 / 账户 id 任一都返回 null（不许猜）", () => {
    expect(parseReconcileEntry({ ...OK, provider: "" })).toBeNull();
    expect(parseReconcileEntry({ ...OK, group: "  " })).toBeNull();
    expect(parseReconcileEntry({ ...OK, account: undefined })).toBeNull();
  });

  it("账本 id 非数字或非正数一律 null", () => {
    // Number("") === 0、Number("abc") === NaN —— 只判 falsy 会让 "abc" 漏过去
    expect(parseReconcileEntry({ ...OK, ledger: "abc" })).toBeNull();
    expect(parseReconcileEntry({ ...OK, ledger: "" })).toBeNull();
    expect(parseReconcileEntry({ ...OK, ledger: "0" })).toBeNull();
    expect(parseReconcileEntry({ ...OK, ledger: "-3" })).toBeNull();
  });

  it("query 值是数组（重复参数）时取第一个，不整条丢弃", () => {
    const entry = parseReconcileEntry({ ...OK, account: ["acc-1", "acc-2"] });
    expect(entry?.account.id).toBe("acc-1");
  });

  it("账户名缺失时为空串（页面据此回退显示 id）", () => {
    const { name: _omit, ...withoutName } = OK;
    expect(parseReconcileEntry(withoutName)?.accountName).toBe("");
  });
});

describe("entryToQuery", () => {
  it("往返一致（去导入页要带同一组参数）", () => {
    const entry = parseReconcileEntry(OK);
    expect(entry).not.toBeNull();
    expect(parseReconcileEntry(entryToQuery(entry!))).toEqual(entry);
  });

  it("账本 id 串化，页面之间不出现 0 与空串的歧义", () => {
    const entry = parseReconcileEntry(OK)!;
    expect(entryToQuery(entry).ledger).toBe("12");
  });

  it("没有账户名时不带 name 键（避免页面显示空引号）", () => {
    const entry = parseReconcileEntry({
      provider: "tzzb",
      group: "stock",
      account: "acc-1",
      ledger: "12"
    })!;
    expect("name" in entryToQuery(entry)).toBe(false);
  });
});
