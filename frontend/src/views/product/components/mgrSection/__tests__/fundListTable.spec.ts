/**
 * 任职基金表格化（2026-12-23）——源码守卫。
 *
 * 走查问题：原来只渲染「名称 + 任期 + 已卸任」一列，一个管 20 只基金的经理会得到
 * 一长条只有左半边的列表，右半屏全空。四周都是「改回去也不会有人发现」的形态，
 * 故钉三条：
 * 1. 三个收益列仍在（近1月/近3月/近1年），且取的是后端已归一成百分数的字段；
 * 2. **不得再乘 100**——`ratePercentText` 是小数口径，混用会让 2.5% 变成 250%；
 * 3. 默认折叠到 5 条（超过预览条数才出现展开按钮）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const fundList = read("../ManagerFundList.vue");

describe("任职基金表格化（2026-12-23）", () => {
  it("三列区间收益仍在，取后端百分数字段", () => {
    expect(fundList).toContain("ret_1m");
    expect(fundList).toContain("ret_3m");
    expect(fundList).toContain("ret_1y");
    expect(fundList).toContain("近1月");
    expect(fundList).toContain("近3月");
    expect(fundList).toContain("近1年");
  });

  it("不乘 100：后端已把区间收益归一成百分数", () => {
    expect(fundList).not.toMatch(/ret_(1m|3m|1y)\s*\*\s*100/);
    expect(fundList).toContain("signedPercentText");
    expect(fundList).not.toMatch(/ratePercentText\s*\(/);
  });

  it("默认折叠到 5 条，且只在超出预览条数时给展开按钮", () => {
    expect(fundList).toMatch(/PREVIEW_COUNT\s*=\s*5/);
    expect(fundList).toContain("visibleFunds");
    expect(fundList).toContain('v-if="canFold"');
    expect(fundList).toContain("展开全部");
  });
});
