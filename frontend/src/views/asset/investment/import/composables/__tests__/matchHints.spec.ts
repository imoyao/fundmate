import { describe, expect, it } from "vitest";

import {
  MANUAL_CODE_MAX,
  MANUAL_HINT_TEXT,
  MATCH_SEARCH_PLACEHOLDER,
  NO_MATCH_HINT_TEXT,
  PORTFOLIO_CODE_MAX,
  PORTFOLIO_HINT_TEXT,
  UNMATCHED_SKIP_HINT,
  defaultPortfolioCode,
  hasPlausibleNameMatch,
  manualCodeError,
  normalizeFundName,
  normalizeManualCode,
  portfolioCodeError,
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

describe("#3647 投顾组合自建码", () => {
  it("默认码 = LCT- 前缀 + 名称去空白大写，截到列宽", () => {
    expect(defaultPortfolioCode("华夏 90后浪养老")).toBe("LCT-华夏90后浪养老");
    const long = defaultPortfolioCode("一".repeat(40));
    expect(long.length).toBe(PORTFOLIO_CODE_MAX);
    expect(long.startsWith("LCT-")).toBe(true);
  });

  it("合法形态：中英文与横线混排（组合码带中文才有辨识度）", () => {
    expect(portfolioCodeError("LCT-90后浪")).toBe("");
    expect(portfolioCodeError("lct 90后浪")).toBe("");
  });

  it("空值 / 过短 / UNKNOWN 被拒", () => {
    expect(portfolioCodeError("")).toContain("请填写");
    expect(portfolioCodeError("LCT")).toContain("至少 4 位");
    expect(portfolioCodeError("unknown")).toContain("不是有效编码");
  });

  it("超长被拒（与后端 symbol 列宽 30 对齐）", () => {
    expect(portfolioCodeError("LCT-一".repeat(10))).toContain("最长");
  });

  it("组合说明讲清余额口径（用户不能等着净值自动刷新）", () => {
    expect(PORTFOLIO_HINT_TEXT).toContain("余额记账");
    expect(PORTFOLIO_HINT_TEXT).toContain("没有公开净值");
  });
});

describe("名称猜测的排位判据", () => {
  it("归一：去噪词 / 全角括号 / 空白，与后端 clean_fund_name 同口径", () => {
    expect(normalizeFundName("易方达科润混合(LOF)")).toBe("易方达科润混合()");
    expect(normalizeFundName("平安短债（E）")).toBe("平安短债(E)");
    expect(normalizeFundName(" 交银 周期 回报C ")).toBe("交银周期回报C");
  });

  it("普通搜索已命中同一只 → 认为已有像样结果（猜测排后面）", () => {
    expect(hasPlausibleNameMatch(["平安短债债券E"], "平安短债债券E")).toBe(
      true
    );
    // 库内名更短、账单名多一个「债券」：归一后互相包含，仍算命中
    expect(hasPlausibleNameMatch(["平安短债E"], "平安短债债券E")).toBe(true);
  });

  it("4 字前缀相同也算像样命中（库内名多了类型词）", () => {
    expect(
      hasPlausibleNameMatch(["交银周期回报灵活配置混合C"], "交银周期回报C")
    ).toBe(true);
  });

  it("只搜出不相关基金 → 认为没有像样命中（猜测排前面）", () => {
    // 长名称模糊搜索的常态：返回一堆同公司/同类型但名字完全不同的产品。
    // 若按「有结果就不补」判定，猜测会在最需要它的场景下被跳过。
    expect(
      hasPlausibleNameMatch(
        ["华夏成长混合A", "华夏债券C", "华夏沪深300ETF联接A"],
        "国泰国证食品饮料行业指数基金"
      )
    ).toBe(false);
  });

  it("空关键字 / 空候选列表 → 不认为有命中", () => {
    expect(hasPlausibleNameMatch([], "平安短债债券E")).toBe(false);
    expect(hasPlausibleNameMatch(["平安短债E"], "")).toBe(false);
  });

  it("前缀不足 4 字不算命中（避免「华夏」吃掉全公司产品）", () => {
    expect(hasPlausibleNameMatch(["华夏混合A"], "华夏债券A")).toBe(false);
  });
});
