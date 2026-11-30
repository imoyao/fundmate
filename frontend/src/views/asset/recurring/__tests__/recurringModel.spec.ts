import { describe, expect, it } from "vitest";

import {
  SCHEDULE_BIWEEKLY_OPTION,
  SCHEDULE_GROUPS,
  parseScheduleValue,
  scheduleLabel,
  scheduleValueOf
} from "../recurringModel";

describe("scheduleValueOf / parseScheduleValue", () => {
  it("频率与扣款日编码成一个复合值", () => {
    expect(scheduleValueOf("monthly", 15)).toBe("monthly:15");
    expect(scheduleValueOf("weekly", 3)).toBe("weekly:3");
    expect(scheduleValueOf("monthly", null)).toBe("monthly:");
  });

  it("每两周不接受扣款日：编码时丢弃残留的 day，解码恒为 null", () => {
    expect(scheduleValueOf("biweekly", 15)).toBe("biweekly:");
    expect(parseScheduleValue("biweekly:")).toEqual({
      frequency: "biweekly",
      day_of_period: null
    });
    expect(parseScheduleValue("biweekly:15")).toEqual({
      frequency: "biweekly",
      day_of_period: null
    });
  });

  it("编码值可无损往返", () => {
    const cases = [
      { frequency: "monthly", day_of_period: 15 },
      { frequency: "monthly", day_of_period: null },
      { frequency: "weekly", day_of_period: 1 },
      { frequency: "weekly", day_of_period: null }
    ] as const;
    for (const item of cases) {
      expect(
        parseScheduleValue(scheduleValueOf(item.frequency, item.day_of_period))
      ).toEqual({
        frequency: item.frequency,
        day_of_period: item.day_of_period
      });
    }
  });

  it("无法识别或扣款日非法的值回落「每月 · 按开始日期」", () => {
    expect(parseScheduleValue("")).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseScheduleValue("daily:1")).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseScheduleValue("monthly:abc")).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseScheduleValue("monthly:0")).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
  });
});

describe("scheduleLabel", () => {
  it("周投文案只带一个「周」（不允许「每周周一」）", () => {
    expect(scheduleLabel("weekly", 3)).toBe("每周三");
    expect(scheduleLabel("weekly", 1)).toBe("每周一");
    expect(scheduleLabel("weekly", null)).toBe("每周");
  });

  it("月投 / 双周投文案", () => {
    expect(scheduleLabel("monthly", 15)).toBe("每月 15 日");
    expect(scheduleLabel("monthly", null)).toBe("每月");
    expect(scheduleLabel("biweekly", null)).toBe("每两周");
  });
});

describe("SCHEDULE_GROUPS", () => {
  const monthly = SCHEDULE_GROUPS.find(group => group.label === "每月");
  const weekly = SCHEDULE_GROUPS.find(group => group.label === "每周");

  it("每月覆盖 1~28 日，且没有 29~31（2 月会跳月）", () => {
    const days = (monthly?.options ?? [])
      .map(opt => parseScheduleValue(opt.value).day_of_period)
      .filter((day): day is number => day !== null);
    expect(days).toEqual(Array.from({ length: 28 }, (_, i) => i + 1));
  });

  it("每周覆盖周一~周日，1=周一与后端一致", () => {
    const days = (weekly?.options ?? [])
      .map(opt => parseScheduleValue(opt.value).day_of_period)
      .filter((day): day is number => day !== null);
    expect(days).toEqual([1, 2, 3, 4, 5, 6, 7]);
  });

  it("选项文案与列表页的 scheduleLabel 同源", () => {
    const options = [
      SCHEDULE_BIWEEKLY_OPTION,
      ...SCHEDULE_GROUPS.flatMap(group => group.options)
    ].filter(opt => parseScheduleValue(opt.value).day_of_period !== null);
    for (const opt of options) {
      const parsed = parseScheduleValue(opt.value);
      expect(opt.label).toBe(
        scheduleLabel(parsed.frequency, parsed.day_of_period)
      );
    }
  });
});
