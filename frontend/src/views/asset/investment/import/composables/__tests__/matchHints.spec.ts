import { describe, expect, it } from "vitest";

import {
  MATCH_SEARCH_PLACEHOLDER,
  NO_MATCH_HINT_TEXT,
  UNMATCHED_SKIP_HINT,
  shouldShowNoMatchHint
} from "../matchHints";

describe("匹配抽屉「搜不到」提示判据", () => {
  it("刚打开抽屉（未搜过、结果为初始空数组）不提示", () => {
    // 反向判据：抽屉打开时 searchInputs 已预填产品名，若只看「结果为空」就会
    // 一进抽屉满屏「未搜到」——把「什么都没发生」说成「搜过了没有」。
    expect(shouldShowNoMatchHint([], false)).toBe(false);
  });

  it("搜索请求尚未返回（results 为 undefined）不提示", () => {
    expect(shouldShowNoMatchHint(undefined, false)).toBe(false);
    expect(shouldShowNoMatchHint(undefined, true)).toBe(false);
  });

  it("搜过且确实 0 条才提示", () => {
    expect(shouldShowNoMatchHint([], true)).toBe(true);
  });

  it("搜过且有候选不提示", () => {
    expect(
      shouldShowNoMatchHint([{ code: "F001", name: "某基金" }], true)
    ).toBe(false);
  });
});

describe("提示文案", () => {
  it("「搜不到」说明讲清原因与真实出口，且不承诺手填", () => {
    // 反向判据：实现里抽屉没有手填编码的入口（预览页代码编辑只开放给打新中签），
    // 文案若写「请手动填写登记编码」就是指向一个不存在的地方——这条把它钉住。
    expect(NO_MATCH_HINT_TEXT).not.toContain("手动填写");
    expect(NO_MATCH_HINT_TEXT).not.toContain("填写登记编码");
    expect(NO_MATCH_HINT_TEXT).toContain("不在公募基金名录");
    expect(NO_MATCH_HINT_TEXT).toContain("不会被导入");
  });

  it("常驻说明给出「不填」的真实后果", () => {
    expect(UNMATCHED_SKIP_HINT).toContain("不会被导入");
    expect(UNMATCHED_SKIP_HINT.length).toBeGreaterThan(8);
  });

  it("搜索占位符不写死成「基金」（品类已含银行理财）", () => {
    expect(MATCH_SEARCH_PLACEHOLDER).not.toContain("基金");
    expect(MATCH_SEARCH_PLACEHOLDER.length).toBeGreaterThan(4);
  });
});
