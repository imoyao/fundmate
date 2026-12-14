import { describe, expect, it } from "vitest";

import {
  MANUAL_CODE_MAX,
  MANUAL_HINT_TEXT,
  MATCH_SEARCH_PLACEHOLDER,
  NO_MATCH_HINT_TEXT,
  UNMATCHED_SKIP_HINT,
  manualCodeError,
  normalizeManualCode,
  shareClassOf,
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
  it("「搜不到」说明指向手填入口，不承诺系统里没有的东西", () => {
    // 判据反转（#3625）：初版这里断言文案**不得**出现「手动填」，因为当时抽屉
    // 确实没有手填入口——文案指向不存在的功能比不提示更糟。现在手填入口已落地，
    // 断言改为「必须指向它」，否则用户读到的唯一出口仍是「不会被导入」。
    expect(NO_MATCH_HINT_TEXT).toContain("手动填");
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

describe("手填代码的结构校验（不查名录）", () => {
  it("去空白并转大写：粘贴带的空格与大小写不能变成不同身份键", () => {
    expect(normalizeManualCode(" 000 356 ")).toBe("000356");
    expect(normalizeManualCode("c10 abcd")).toBe("C10ABCD");
  });

  it("合法形态通过：6 位场外码 / 场内码 / 银行理财登记编码", () => {
    for (const code of ["000356", "SH600519", "C10ABCDEF", "F001.OTC"]) {
      expect(manualCodeError(code), code).toBe("");
    }
  });

  it("空值 / 过短 / 含非法字符被拒", () => {
    expect(manualCodeError("")).toContain("请填写");
    expect(manualCodeError("   ")).toContain("请填写");
    expect(manualCodeError("000")).toContain("至少 4 位");
    expect(manualCodeError("000356 沪深")).toContain("至少 4 位");
  });

  it("挡掉 UNKNOWN：填它等于没填，缺码判据仍会把这行算成缺码", () => {
    // 反向判据：券商解析失败给的就是 `UNKNOWN`，用户复制粘贴进手填框很自然；
    // 放行会得到一个「看起来补过了、实际仍缺码」的行。
    expect(manualCodeError("unknown")).toContain("不是有效代码");
    expect(manualCodeError("__CASH__")).toContain("不是有效代码");
  });

  it("超长被拒（登记编码 14 位，留余量到 20）", () => {
    expect(manualCodeError("A".repeat(MANUAL_CODE_MAX + 1))).toContain("最长");
  });

  it("手填说明必须讲清「不校验名录」与「净值可能取不到」", () => {
    expect(MANUAL_HINT_TEXT).toContain("不");
    expect(MANUAL_HINT_TEXT).toContain("名录");
    expect(MANUAL_HINT_TEXT).toContain("净值");
  });
});

describe("份额类别识别", () => {
  it("末尾 A/C/E/I/Y 识别为份额类别", () => {
    expect(shareClassOf("南方丰元信用增强债券C")).toBe("C");
    expect(shareClassOf("南方丰元信用增强债券A")).toBe("A");
  });

  it("品种后缀不算份额类别（ETF/LOF/QDII 的末字母会被误判成 F/D/I）", () => {
    expect(shareClassOf("华夏沪深300ETF")).toBe("");
    expect(shareClassOf("华夏沪深300ETF联接A")).toBe("A");
  });
});
