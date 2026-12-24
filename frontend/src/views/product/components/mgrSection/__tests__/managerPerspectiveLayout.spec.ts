/**
 * 经理透视双栏布局守卫（2026-12-22 走查反馈）。
 *
 * 用户反馈三点，均属「改回去也没人发现」的形态，钉成可执行判据：
 * 1. 标题是「经理透视」且**不做 Tab 切换**（用户根本不会点 Tab）——两栏要同时渲染；
 * 2. 左栏「经理评分」、右栏「画像」两个子标题都在；
 * 3. 画像右栏只留业绩概览 + 风险指标，档案第一行（从业年限/在管规模/在管基金/
 *    学历）与首屏重复，已删——不得回退。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const shell = read("../ManagerScore.vue");
const ttfund = read("../ManagerScoreTtfund.vue");
const strip = (t: string) =>
  t.replace(/\/\*[\s\S]*?\*\//g, "").replace(/<!--[\s\S]*?-->/g, "");
const shellCode = strip(shell);
const ttCode = strip(ttfund);

describe("经理透视双栏布局", () => {
  it("标题改为经理透视，且不再有 SegmentedControl Tab", () => {
    expect(shellCode).toContain("经理透视");
    expect(shellCode).not.toContain("SegmentedControl");
    expect(shellCode).not.toMatch(/activeTab|activeProvider|sourceOptions/);
  });

  it("两栏同时渲染，子标题为经理评分与画像", () => {
    expect(shellCode).toContain('class="mgr-score__cols"');
    expect(shellCode).toContain("经理评分");
    expect(shellCode).toContain("画像");
    // 两栏各自的条件渲染，不共享 activeSource
    expect(shellCode).toContain('v-if="htbrPayload"');
    expect(shellCode).toContain('v-if="ttPayload"');
  });

  it("失败不消失的判据仍然成立（与 fallback 守卫一致）", () => {
    const section = shellCode.match(/<section\b[^>]*class="mgr-score"[^>]*>/);
    expect(section).not.toBeNull();
    expect(section![0]).not.toMatch(/v-if/);
    expect(shellCode).not.toContain('v-if="!failed"');
    expect(shellCode).toContain('v-else-if="failed"');
  });
});

describe("画像右栏只留业绩概览与风险指标", () => {
  it("业绩概览与风险指标都在", () => {
    expect(ttCode).toContain("业绩概览");
    expect(ttCode).toContain("风险指标");
  });

  it("档案第一行与代表基金段已删，不得回退", () => {
    expect(ttCode).not.toContain("profileFacts");
    expect(ttCode).not.toContain("从业年限");
    expect(ttCode).not.toContain("在管规模");
    expect(ttCode).not.toContain("代表基金：");
  });
});
