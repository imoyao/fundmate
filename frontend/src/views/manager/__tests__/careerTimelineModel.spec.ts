/**
 * 职业生涯时间线：行模型（纯函数）与共用组件结构。
 *
 * 钉住的是这次改版的三条判断：
 * 1. 断点不再是另起一段的灰字——`unavailable` 断点是某个无净值段的复述，不重复画；
 *    对不上任何段的才画成 ghost 段（2017 → 2019 那种窗口外的无净值任职）；
 * 2. `gap` 空档只写「日期空档 · 时长」，不重复上下两段的日期；
 * 3. 颜色只留给收益数字：组件里不再有按序号轮换的彩条，也不出现硬编码色值。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { CareerGap, CareerSegment } from "@/api/products/managerCareer";
import {
  buildCareerTimelineItems,
  careerReasonText,
  daysBetween,
  gapDurationLabel,
  gapRowLabel,
  parseIsoDate,
  segmentNote,
  stabilitySummary
} from "../components/careerTimelineModel";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

function seg(over: Partial<CareerSegment> = {}): CareerSegment {
  return {
    stint_key: "s1",
    company_id: 1,
    company_name: "招商基金",
    org_type: "public_fund",
    start_date: "2022-11-18",
    end_date: null,
    is_current: true,
    representative: null,
    available: true,
    reason: null,
    return_pct: null,
    points: [],
    metrics: {
      annualized_return_pct: 19.27,
      max_drawdown_pct: -24.37,
      style_exposure: null,
      style_period: null,
      reason: null
    },
    ...over
  };
}

function gap(over: Partial<CareerGap> = {}): CareerGap {
  return {
    kind: "gap",
    start: "2022-03-04",
    end: "2022-11-18",
    reason: null,
    level: 1,
    ...over
  };
}

describe("日期与空档时长", () => {
  it("按 UTC 解析 ISO 日期，非法输入返回 null", () => {
    expect(parseIsoDate("2022-03-04")).toBe(Date.UTC(2022, 2, 4));
    expect(parseIsoDate("2022-3-4")).toBeNull();
    expect(parseIsoDate(null)).toBeNull();
    expect(parseIsoDate("")).toBeNull();
  });

  it("daysBetween 任一端缺失返回 null", () => {
    expect(daysBetween("2022-03-04", "2022-11-18")).toBe(259);
    expect(daysBetween(null, "2022-11-18")).toBeNull();
    expect(daysBetween("2022-03-04", null)).toBeNull();
  });

  it("不足一个月说「N 天」", () => {
    expect(gapDurationLabel("2018-06-28", "2018-07-02")).toBe("4 天");
    expect(gapDurationLabel("2018-01-01", "2018-01-20")).toBe("19 天");
  });

  it("一个月以上说「约 N 个月」，满一年说「约 N 年 M 个月」", () => {
    expect(gapDurationLabel("2022-03-04", "2022-11-18")).toBe("约 9 个月");
    expect(gapDurationLabel("2014-08-31", "2015-03-09")).toBe("约 6 个月");
    expect(gapDurationLabel("2017-07-18", "2019-07-26")).toBe("约 2 年");
    expect(gapDurationLabel("2014-01-01", "2015-04-01")).toBe("约 1 年 3 个月");
  });

  it("起止缺失或倒挂时不给数字（只写「日期空档」）", () => {
    expect(gapDurationLabel(null, "2022-11-18")).toBe("");
    expect(gapDurationLabel("2022-11-18", "2022-03-04")).toBe("");
    expect(gapDurationLabel("2022-03-04", "2022-03-04")).toBe("");
    expect(gapRowLabel(null, "2022-11-18")).toBe("日期空档");
  });

  it("空档整句是「日期空档 · 时长」", () => {
    expect(gapRowLabel("2022-03-04", "2022-11-18")).toBe(
      "日期空档 · 约 9 个月"
    );
  });
});

describe("原因文案：两种密度都不写实现承诺", () => {
  it("no_public_nav：简报只留事实，详报补「为什么」", () => {
    expect(careerReasonText("no_public_nav", false)).toBe("无公开净值");
    expect(careerReasonText("no_public_nav", true)).toBe(
      "无公开净值（公转私 / 无净值覆盖）"
    );
  });

  it("任何密度都不出现「不硬连 / 显式留空」这类机制说明", () => {
    for (const detailed of [false, true]) {
      for (const reason of ["no_public_nav", "no_fund_history", null]) {
        const text = careerReasonText(reason, detailed);
        expect(text).not.toMatch(/不硬连|显式留空|水平延续|不插值/);
      }
    }
  });

  it("有净值的段没有附注", () => {
    expect(segmentNote(seg(), false)).toBe("");
    expect(
      segmentNote(seg({ available: false, reason: "no_public_nav" }), false)
    ).toBe("无公开净值");
  });
});

describe("合并成同一根轴上的行", () => {
  it("真实数据：unavailable 断点复述段时不重复画，只剩段 + 一个空档 + 前导 ghost", () => {
    const items = buildCareerTimelineItems(
      [
        seg({
          stint_key: "caitong",
          company_name: "财通基金",
          start_date: "2019-11-20",
          end_date: "2022-03-04",
          is_current: false,
          available: false,
          reason: "no_public_nav"
        }),
        seg({ stint_key: "zhaoshang" })
      ],
      [
        // 2019-11-20 → 2022-03-04 这条就是财通段本身，不该再画一行
        gap({
          kind: "unavailable",
          start: "2019-11-20",
          end: "2022-03-04",
          reason: "no_public_nav"
        }),
        gap({ kind: "gap", start: "2022-03-04", end: "2022-11-18" }),
        // 窗口外的无净值任职：没有对应段，画成 ghost
        gap({
          kind: "unavailable",
          start: "2017-07-18",
          end: "2019-07-26",
          reason: "no_public_nav"
        })
      ]
    );

    expect(items.map(item => item.type)).toEqual([
      "ghost",
      "segment",
      "gap",
      "segment"
    ]);
    expect(items[0]).toMatchObject({
      start: "2017-07-18",
      end: "2019-07-26",
      note: "无公开净值"
    });
    expect(items[2]).toMatchObject({
      start: "2022-03-04",
      end: "2022-11-18",
      label: "日期空档 · 约 9 个月"
    });
  });

  it("ghost 的说明随 detailed 变化", () => {
    const items = buildCareerTimelineItems(
      [],
      [
        gap({
          kind: "unavailable",
          start: "2017-07-18",
          end: "2019-07-26",
          reason: "no_public_nav"
        })
      ],
      true
    );
    expect(items[0]).toMatchObject({
      type: "ghost",
      note: "无公开净值（公转私 / 无净值覆盖）"
    });
  });

  it("段缺日期的那一头不参与去重比较（断点起点会取上一段终点）", () => {
    const items = buildCareerTimelineItems(
      [
        seg({
          start_date: null,
          end_date: "2020-01-01",
          available: false,
          reason: "no_public_nav",
          is_current: false
        })
      ],
      [
        gap({
          kind: "unavailable",
          start: "2019-01-01",
          end: "2020-01-01",
          reason: "no_public_nav"
        })
      ]
    );
    expect(items.map(item => item.type)).toEqual(["segment"]);
  });

  it("有净值的段不会被 unavailable 断点吞掉", () => {
    const items = buildCareerTimelineItems(
      [
        seg({
          start_date: "2019-11-20",
          end_date: "2022-03-04",
          is_current: false
        })
      ],
      [
        gap({
          kind: "unavailable",
          start: "2019-11-20",
          end: "2022-03-04",
          reason: "no_public_nav"
        })
      ]
    );
    expect(items.map(item => item.type)).toEqual(["segment", "ghost"]);
  });

  it("乱序输入也按时间排好：段在前、空档在其后、ghost 插到最前", () => {
    const items = buildCareerTimelineItems(
      [
        seg({ stint_key: "b", start_date: "2022-11-18", end_date: null }),
        seg({
          stint_key: "a",
          start_date: "2015-03-09",
          end_date: "2018-06-28",
          is_current: false
        })
      ],
      [
        gap({ kind: "gap", start: "2018-06-28", end: "2022-11-18" }),
        gap({
          kind: "unavailable",
          start: "2012-04-16",
          end: "2014-08-31",
          reason: "no_fund_history"
        })
      ]
    );
    expect(items.map(item => item.type)).toEqual([
      "ghost",
      "segment",
      "gap",
      "segment"
    ]);
    expect(
      items.filter(item => item.type === "segment").map(item => item.key)
    ).toEqual(["segment:a", "segment:b"]);
  });

  it("空档两端缺日期就不画（没有位置也编不出时长）", () => {
    const items = buildCareerTimelineItems(
      [seg()],
      [
        gap({ kind: "gap", start: null, end: "2022-11-18" }),
        gap({ kind: "gap", start: "2022-03-04", end: null })
      ]
    );
    expect(items.map(item => item.type)).toEqual(["segment"]);
  });
});

describe("收尾总结", () => {
  const stability = {
    coverage: "available",
    company_count: 2,
    company_names: ["财通基金", "招商基金"],
    stint_count: 2,
    covered_years: 6.4,
    gap_count: 2,
    annualized_dispersion_pp: 11.43,
    narrative: "2 家公司 2 段任职，覆盖 6.4 年",
    disclaimer: "跨公司任职不是投资评分或建议。"
  };

  it("narrative 原样展示，不截字符串", () => {
    expect(stabilitySummary(stability, false)).toEqual([
      "2 家公司 2 段任职，覆盖 6.4 年"
    ]);
  });

  it("详报才追加「各段年化极差」；后端没算就不写", () => {
    expect(stabilitySummary(stability, true)).toEqual([
      "2 家公司 2 段任职，覆盖 6.4 年",
      "各段年化极差 11.43 个百分点"
    ]);
    expect(
      stabilitySummary({ ...stability, annualized_dispersion_pp: null }, true)
    ).toEqual(["2 家公司 2 段任职，覆盖 6.4 年"]);
  });

  it("没有 narrative 就没有收尾行", () => {
    expect(stabilitySummary(null, true)).toEqual([]);
  });
});

describe("共用组件的结构判据", () => {
  const component = read("../components/CareerTimeline.vue");
  const style = component.match(/<style[\s\S]*<\/style>/)?.[0] ?? "";
  const matrix = read(
    "../../product/components/mgrSection/ManagerEvidenceMatrix.vue"
  );
  const report = read("../components/ReportCareerTimeline.vue");

  it("两处宿主都用同一个 CareerTimeline，不再各写一套彩条 / 断点", () => {
    expect(matrix).toContain("<CareerTimeline");
    expect(report).toContain("<CareerTimeline");
    expect(matrix).not.toContain("is-band-");
    expect(report).not.toContain("is-band-");
    expect(matrix).not.toContain("断点：");
    expect(report).not.toContain("断点：");
  });

  it("颜色只留给收益数字：样式里没有按序号轮换的彩色左边框，也没有硬编码 hex", () => {
    expect(style).not.toMatch(/is-band-\d/);
    expect(style).not.toMatch(/border-left:\s*4px/);
    expect(style).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    // 涨红跌绿只出现在 b.is-up / b.is-down 两条规则里
    expect(style.match(/var\(--color-(rise|fall)-ink\)/g)?.length).toBe(2);
  });

  it("收尾的跨公司稳定性走 BasisTip 问号，口径不常驻正文", () => {
    expect(component).toContain("<BasisTip");
    expect(component).toContain(':text="summaryTip"');
    expect(component).toContain("跨公司稳定性");
    expect(component).not.toContain("disclaimer }}");
  });

  it("无净值段写「—」并留一行原因；在任段 / 空心节点有对应状态类", () => {
    expect(component).toContain("drawdownText(item.segment)");
    expect(component).toContain("returnText(item.segment)");
    expect(component).toContain("is-hollow");
    expect(component).toContain("is-current");
    expect(component).toContain("is-gap");
  });
});
