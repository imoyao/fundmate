import { describe, expect, it } from "vitest";

import {
  SCHEDULE_DAY_AUTO,
  SCHEDULE_OPTIONS,
  parseSchedulePath,
  scheduleLabel,
  schedulePathOf
} from "../recurringModel";

describe("schedulePathOf / parseSchedulePath", () => {
  it("频率与扣款日编码成一条级联路径", () => {
    expect(schedulePathOf("monthly", 15)).toEqual(["monthly", "15"]);
    expect(schedulePathOf("weekly", 3)).toEqual(["weekly", "3"]);
    expect(schedulePathOf("monthly", null)).toEqual([
      "monthly",
      SCHEDULE_DAY_AUTO
    ]);
  });

  it("每两周不接受扣款日：路径只有一级，解码恒为 null", () => {
    expect(schedulePathOf("biweekly", 15)).toEqual(["biweekly"]);
    expect(parseSchedulePath(["biweekly"])).toEqual({
      frequency: "biweekly",
      day_of_period: null
    });
    expect(parseSchedulePath(["biweekly", "15"])).toEqual({
      frequency: "biweekly",
      day_of_period: null
    });
  });

  it("路径可无损往返", () => {
    const cases = [
      { frequency: "monthly", day_of_period: 15 },
      { frequency: "monthly", day_of_period: null },
      { frequency: "weekly", day_of_period: 1 },
      { frequency: "weekly", day_of_period: null },
      { frequency: "biweekly", day_of_period: null }
    ] as const;
    for (const item of cases) {
      expect(
        parseSchedulePath(schedulePathOf(item.frequency, item.day_of_period))
      ).toEqual({
        frequency: item.frequency,
        day_of_period: item.day_of_period
      });
    }
  });

  it("无法识别或扣款日非法的路径回落「每月 · 按开始日期」", () => {
    expect(parseSchedulePath(null)).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseSchedulePath([])).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseSchedulePath(["daily", "1"])).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseSchedulePath(["monthly", "abc"])).toEqual({
      frequency: "monthly",
      day_of_period: null
    });
    expect(parseSchedulePath(["monthly", SCHEDULE_DAY_AUTO])).toEqual({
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

describe("SCHEDULE_OPTIONS", () => {
  const monthly = SCHEDULE_OPTIONS.find(node => node.value === "monthly");
  const weekly = SCHEDULE_OPTIONS.find(node => node.value === "weekly");
  const biweekly = SCHEDULE_OPTIONS.find(node => node.value === "biweekly");

  it("每月第二级覆盖「按开始日期」+ 1~28 日，没有 29~31（2 月会跳月）", () => {
    const values = (monthly?.children ?? []).map(node => node.value);
    expect(values).toEqual([
      SCHEDULE_DAY_AUTO,
      ...Array.from({ length: 28 }, (_, i) => String(i + 1))
    ]);
  });

  it("每周第二级覆盖「按开始日期」+ 周一~周日，1=周一与后端一致", () => {
    const values = (weekly?.children ?? []).map(node => node.value);
    expect(values).toEqual([
      SCHEDULE_DAY_AUTO,
      ...Array.from({ length: 7 }, (_, i) => String(i + 1))
    ]);
    expect((weekly?.children ?? [])[1]?.label).toBe("周一");
  });

  it("每两周没有第二级（叶子节点）", () => {
    expect(biweekly?.children).toBeUndefined();
    expect(biweekly?.label).toBe("每两周");
  });
});
