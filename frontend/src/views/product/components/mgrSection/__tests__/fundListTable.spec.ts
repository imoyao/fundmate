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

/**
 * 现状三列：类型 / 规模 / 股票仓位（#4040）。
 *
 * 用户 12-23 的原话是「现在这个表只有一个名称，我不知道现在最新状态是什么样子」。
 * 这三列补的是「横向扫一眼就能比」——所以它们**必须留在表里**，不能挪进 tooltip
 * （tooltip 不可比），也不能因为覆盖率不足六成就退回空列。
 */
describe("现状三列（#4040）", () => {
  it("三列都在表内，取后端字段", () => {
    expect(fundList).toContain('label="类型"');
    expect(fundList).toContain('label="规模"');
    expect(fundList).toContain('label="股票仓位"');
    expect(fundList).toContain("fund_type");
    expect(fundList).toContain("equity_position");
    expect(fundList).toContain("scale_as_of");
  });

  it("百分数与亿元都是后端已归一的口径，前端不得再乘 100", () => {
    expect(fundList).not.toMatch(/equity_position\s*\*\s*100/);
    expect(fundList).toMatch(/toFixed\(2\)/);
  });

  it("缺值用「—」而不是 0：`0` 是真实仓位，只有 null 才是未披露", () => {
    // 两个格式化函数都必须用 `== null` 判缺失（`!v` 会把 0 误判成缺失）
    expect(fundList).toMatch(/v\s*==\s*null\)\s*return DASH/);
    expect(fundList).toMatch(/fund_type \|\| DASH/);
    expect(fundList).not.toMatch(/if \(!v\) return DASH/);
  });

  it("季报口径的规模与仓位都带报告期标签，估算口径不编报告期", () => {
    expect(fundList).toContain("scaleNote");
    expect(fundList).toContain("positionNote");
    expect(fundList).toMatch(/季报/);
    expect(fundList).toMatch(/equity_position_period/);
  });

  it("口径说明走表头问号悬停，不铺页脚正文", () => {
    // 两个口径常量与 BasisTip 同在，用户 hover 表头 ⓘ 才能看到「—」的原因
    expect(fundList).toContain("BasisTip");
    expect(fundList).toContain("SCALE_BASIS");
    expect(fundList).toContain("POSITION_BASIS");
    expect(fundList).toContain("未披露显示「—」");
    expect(fundList).toContain("最近季报期末净资产");
    // 模板里不得再常驻这句解释（它只允许出现在 <script> 的 tooltip 常量里）
    const template =
      fundList.match(/<template>([\s\S]*)<\/template>/)?.[1] ?? "";
    expect(template).not.toContain("最近季报期末净资产");
    expect(template).not.toContain("未披露显示「—」");
    expect((template.match(/#header/g) ?? []).length).toBeGreaterThanOrEqual(2);
  });
});
