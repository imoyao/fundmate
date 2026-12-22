import { describe, expect, it } from "vitest";
import type { ManagerProfileResult } from "@/api/products";
import {
  MANAGER_SCORE_TIP,
  REPRESENTATIVE_TIP,
  annualBarHeight,
  bulletBand,
  bulletBarPercent,
  bestReturnClass,
  bestReturnValueColor,
  connectPath,
  fundsTruncated,
  hasTenureData,
  percentText,
  rankBarPercent,
  rankCellText,
  rankText,
  ratePercentText,
  representativeAnnualizedText,
  representativeTip,
  rateValueColor,
  signedPercentText,
  styleIsKey,
  styleTierClass,
  tenureCaption,
  tenureSpan
} from "../mgrModel";

const profile = (over: Partial<ManagerProfileResult> = {}) =>
  ({ funds: [], fund_count: 0, ...over }) as unknown as ManagerProfileResult;

describe("bestReturnClass：涨跌色由前端按符号决定", () => {
  it("缺失不涂色（不是「跌」）", () => {
    expect(bestReturnClass(null)).toBe("");
    expect(bestReturnClass(undefined)).toBe("");
  });

  it("0 归为涨：不涨不跌不涂绿", () => {
    expect(bestReturnClass(0)).toBe("is-rise");
  });

  it("正负分档", () => {
    expect(bestReturnClass(12.5)).toBe("is-rise");
    expect(bestReturnClass(-0.01)).toBe("is-fall");
  });
});

describe("bestReturnValueColor：喂给 MetricCard.valueColor 的令牌", () => {
  it("涨红跌绿用文字级令牌（AA 达标），与 class 判据同源", () => {
    expect(bestReturnValueColor(12.5)).toBe("var(--color-rise-ink)");
    expect(bestReturnValueColor(0)).toBe("var(--color-rise-ink)");
    expect(bestReturnValueColor(-0.01)).toBe("var(--color-fall-ink)");
  });

  it("缺失返回 undefined（MetricCard 回退中性色，不误涂绿）", () => {
    expect(bestReturnValueColor(null)).toBeUndefined();
    expect(bestReturnValueColor(undefined)).toBeUndefined();
  });
});

describe("tenureCaption：口径必须写出来", () => {
  it("没有任期数据时不给副文案（不凭空解释）", () => {
    expect(tenureCaption(null)).toBeUndefined();
    expect(tenureCaption(undefined)).toBeUndefined();
  });

  it("按数据来源分两种口径", () => {
    expect(tenureCaption({ basis: "em_days_derived" })).toBe("自首次任职起算");
    expect(tenureCaption({ basis: "start_date" })).toBe("按任职起始日推算");
    expect(tenureCaption({})).toBe("按任职起始日推算");
  });
});

describe("styleTierClass：强度阶梯不是评价", () => {
  it("metric 维度的 low/high 落两端", () => {
    expect(styleTierClass("concentration_low")).toBe("is-low");
    expect(styleTierClass("concentration_high")).toBe("is-high");
  });

  it("size 维度的 small/large 复用同一阶梯", () => {
    expect(styleTierClass("cap_size_small")).toBe("is-low");
    expect(styleTierClass("cap_size_large")).toBe("is-high");
  });

  it("未知后缀与前向兼容：落中性档，不报错", () => {
    expect(styleTierClass("turnover_balanced")).toBe("is-mid");
    expect(styleTierClass("weird")).toBe("is-mid");
    expect(styleTierClass("")).toBe("is-mid");
  });

  it("只看最后一段后缀：中间带 low 不影响", () => {
    expect(styleTierClass("low_turnover_high")).toBe("is-high");
  });
});

describe("styleIsKey：主标签两档归一（对齐 HTML .tag.key）", () => {
  it("high/large 是主标签（品牌色强调）", () => {
    expect(styleIsKey("concentration_high")).toBe(true);
    expect(styleIsKey("cap_size_large")).toBe(true);
  });

  it("low/small/mid 都是次标签（柔和灰底）", () => {
    expect(styleIsKey("concentration_low")).toBe(false);
    expect(styleIsKey("cap_size_small")).toBe(false);
    expect(styleTierClass("turnover_balanced")).toBe("is-mid");
    expect(styleIsKey("turnover_balanced")).toBe(false);
  });

  it("与 styleTierClass 同源：判据不产生第二套口径", () => {
    for (const key of [
      "concentration_high",
      "concentration_mid",
      "concentration_low",
      "industry_high",
      "weird"
    ]) {
      expect(styleIsKey(key)).toBe(styleTierClass(key) === "is-high");
    }
  });
});

describe("hasTenureData", () => {
  it("四个信号位任一有值即算有数据", () => {
    expect(hasTenureData(profile({ appointment_date: "2015-01-01" }))).toBe(
      true
    );
    expect(hasTenureData(profile({ tenure_display: {} as never }))).toBe(true);
    expect(hasTenureData(profile({ sum_scale: 0 }))).toBe(true);
    expect(
      hasTenureData(
        profile({
          funds: [{ fund_code: "X", start_date: "2020-01-01" }] as never
        })
      )
    ).toBe(true);
  });

  it("全空返回 false（于是会渲染「尚未同步」说明）", () => {
    expect(hasTenureData(profile())).toBe(false);
    expect(hasTenureData(null)).toBe(false);
  });
});

describe("fundsTruncated", () => {
  it("总数大于已返回数才算被截断", () => {
    expect(
      fundsTruncated(profile({ fund_count: 42, funds: new Array(20) as never }))
    ).toBe(true);
    expect(
      fundsTruncated(profile({ fund_count: 3, funds: new Array(3) as never }))
    ).toBe(false);
  });

  it("没有档案时不提示截断", () => {
    expect(fundsTruncated(null)).toBe(false);
  });
});

describe("tenureSpan", () => {
  it("精度到月，在任写「至今」", () => {
    expect(tenureSpan("2020-03-01", null)).toBe("2020-03 ~ 至今");
    expect(tenureSpan("2020-03-01", "2021-07-15")).toBe("2020-03 ~ 2021-07");
  });

  it("没有起始日整段不渲染（不显示「— ~ —」）", () => {
    expect(tenureSpan(null, "2021-07-15")).toBeUndefined();
    expect(tenureSpan(undefined, undefined)).toBeUndefined();
    expect(tenureSpan("", null)).toBeUndefined();
  });
});

describe("ratePercentText", () => {
  it("小数收益率转带符号百分比（红涨绿跌由调用方判）", () => {
    expect(ratePercentText(0.09)).toBe("+9.00%");
    expect(ratePercentText(-0.1602)).toBe("-16.02%");
    expect(ratePercentText(0)).toBe("0.00%");
  });

  it("缺失/非有限值不显示（不把算不出当 0）", () => {
    expect(ratePercentText(null)).toBeUndefined();
    expect(ratePercentText(undefined)).toBeUndefined();
    expect(ratePercentText(NaN)).toBeUndefined();
  });
});

describe("annualBarHeight", () => {
  it("柱长与绝对值成正比、上限半区 50%（0 中线起）", () => {
    expect(annualBarHeight(0.2, 0.2)).toBe(50);
    expect(annualBarHeight(0.1, 0.2)).toBe(25);
    expect(annualBarHeight(-0.1, 0.2)).toBe(25); // 负值同高度，方向由模板决定
    expect(annualBarHeight(0, 0.2)).toBe(0);
  });

  it("无最大值 / 无效值不画柱", () => {
    expect(annualBarHeight(0.1, 0)).toBe(0);
    expect(annualBarHeight(null, 0.2)).toBe(0);
    expect(annualBarHeight(NaN, 0.2)).toBe(0);
  });
});

describe("rateValueColor", () => {
  it("涨跌色与 bestReturnValueColor 同源（0 归涨、缺失中性）", () => {
    expect(rateValueColor(0.05)).toBe("var(--color-rise-ink)");
    expect(rateValueColor(-0.05)).toBe("var(--color-fall-ink)");
    expect(rateValueColor(0)).toBe("var(--color-rise-ink)");
    expect(rateValueColor(null)).toBeUndefined();
  });
});

describe("代表作口径（#1864）：标题显示术语，口径只进问号悬停", () => {
  it("口径短语是「在任满 1 年 · 权益类优先 · 任期年化」那一句", () => {
    expect(REPRESENTATIVE_TIP).toContain("在任满 1 年");
    expect(REPRESENTATIVE_TIP).toContain("权益类优先");
    // 阈值必须是可执行的数字（3 个百分点），不是「差不多」这种词
    expect(REPRESENTATIVE_TIP).toContain("3 个百分点");
  });

  it("悬停文案带出「代表作」术语 + 口径（标题单独显示这三个字）", () => {
    expect(representativeTip()).toBe(`代表作：${REPRESENTATIVE_TIP}`);
    expect(representativeTip("后端口径")).toBe("代表作：后端口径");
  });

  it("年化文本带符号、缺失给 undefined（不写 0%）", () => {
    expect(representativeAnnualizedText(0.1234)).toBe("+12.34%");
    expect(representativeAnnualizedText(-0.05)).toBe("-5.00%");
    expect(representativeAnnualizedText(null)).toBeUndefined();
    expect(representativeAnnualizedText(undefined)).toBeUndefined();
    expect(representativeAnnualizedText(NaN)).toBeUndefined();
  });
});

describe("经理评分 / 画像格式化（2026-12-22）", () => {
  it("评分口径只进悬停，文案含同类池大小不可比", () => {
    expect(MANAGER_SCORE_TIP).toContain("百分位");
    expect(MANAGER_SCORE_TIP).toContain("同类池大小不同");
  });

  it("percentText 已是百分数口径，不再 ×100", () => {
    expect(percentText(43.72)).toBe("43.72%");
    expect(percentText(99)).toBe("99.00%");
    expect(percentText(null)).toBe("—");
    expect(percentText(undefined)).toBe("—");
    expect(percentText(NaN)).toBe("—");
  });

  it("signedPercentText 正数带 +、负数带 -、缺失给 —", () => {
    expect(signedPercentText(6.0094)).toBe("+6.01%");
    expect(signedPercentText(-27.0976)).toBe("-27.10%");
    expect(signedPercentText(0)).toBe("0.00%");
    expect(signedPercentText(null)).toBe("—");
  });

  it("rankText 缺任一给 undefined（不渲染占位）", () => {
    expect(rankText(1081, 1884)).toBe("1081 / 1884");
    expect(rankText(null, 1884)).toBeUndefined();
    expect(rankText(1081, null)).toBeUndefined();
    expect(rankText(undefined, undefined)).toBeUndefined();
  });

  it("rankCellText 带单位明确名次口径，缺任一给 undefined", () => {
    expect(rankCellText(35, 3513)).toBe("第 35 名 · 共 3513 人");
    expect(rankCellText(148, 1654)).toBe("第 148 名 · 共 1654 人");
    expect(rankCellText(null, 3513)).toBeUndefined();
    expect(rankCellText(35, null)).toBeUndefined();
    expect(rankCellText(undefined, undefined)).toBeUndefined();
  });

  it("rankBarPercent 用百分位作条宽并夹到 [2,100]，缺失给 0", () => {
    expect(rankBarPercent(99)).toBe(99);
    expect(rankBarPercent(40.91)).toBe(40.91);
    expect(rankBarPercent(0)).toBe(2); // 保底可见
    expect(rankBarPercent(120)).toBe(100); // 夹上界
    expect(rankBarPercent(null)).toBe(0);
    expect(rankBarPercent(NaN)).toBe(0);
  });

  it("bulletBarPercent 百分位直接作宽度夹到 [0,100]，0 就是 0（区别于名次条保底 2%）", () => {
    expect(bulletBarPercent(99)).toBe(99);
    expect(bulletBarPercent(40.91)).toBe(40.91);
    expect(bulletBarPercent(0)).toBe(0);
    expect(bulletBarPercent(120)).toBe(100);
    expect(bulletBarPercent(null)).toBe(0);
    expect(bulletBarPercent(NaN)).toBe(0);
  });

  it("bulletBand 三档：弱(<50)/中(50~80)/优(≥80)，缺值归弱", () => {
    expect(bulletBand(40.91)).toBe("weak");
    expect(bulletBand(49.99)).toBe("weak");
    expect(bulletBand(50)).toBe("mid");
    expect(bulletBand(70.07)).toBe("mid");
    expect(bulletBand(80)).toBe("strong");
    expect(bulletBand(99)).toBe("strong");
    expect(bulletBand(null)).toBe("weak");
  });

  it("connectPath 带 provider 深链到数据连接页那张卡", () => {
    expect(connectPath("htbr")).toBe("/settings/mcp-connections?provider=htbr");
    expect(connectPath("ttfund")).toBe(
      "/settings/mcp-connections?provider=ttfund"
    );
  });
});
