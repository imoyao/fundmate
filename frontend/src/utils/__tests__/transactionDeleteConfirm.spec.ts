import { describe, expect, it } from "vitest";

import { transactionDeleteConfirmText } from "../transactionDeleteConfirm";

describe("transactionDeleteConfirmText", () => {
  it("普通流水说明重算与成本来源，并带持仓名", () => {
    const text = transactionDeleteConfirmText("贵州茅台");
    expect(text).toContain("贵州茅台");
    expect(text).toContain("重算");
    expect(text).toContain("成本");
  });

  it("转托管腿明确说明成组删除与孤立残留", () => {
    const text = transactionDeleteConfirmText("嘉实原油LOF", {
      isTransfer: true
    });
    expect(text).toContain("同组");
    expect(text).toContain("转出/转入");
    expect(text).toContain("缺少配对腿");
    expect(text).toContain("残留");
  });
});
