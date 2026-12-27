/**
 * 未开通家庭的缩略引导（#4038）——源码守卫。
 *
 * 钉住三条「不把免费层变成全量可见」的边界，以及主组件接线：
 * 1. 结论带必须模糊（`filter: blur`）且 `aria-hidden`（不进读屏）；
 * 2. 示意图带「示意 / 非真实数据」标注，不含真实数值字段；
 * 3. 配额用完（429 + 3004）与未开通（403 + 1007）分支分开，不共用文案。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const preview = read("../deep/DeepGatePreview.vue");
const host = read("../ManagerDeepAnalysis.vue");

describe("DeepGatePreview 缩略引导（#4038）", () => {
  it("结论带模糊处理且 aria-hidden（不可读、不进读屏）", () => {
    expect(preview).toMatch(/filter:\s*blur\(/);
    expect(preview).toContain('aria-hidden="true"');
    expect(preview).toContain("dgate__blur");
    expect(preview).toContain("开通后可见");
  });

  it("示意图显式标注「示意 / 非真实数据」，不渲染任何真实数值字段", () => {
    expect(preview).toMatch(/示意图（非真实数据）/);
    expect(preview).toContain("<svg");
    for (const field of [
      "alpha_annual",
      "max_drawdown",
      "percentile",
      "corr",
      "block.conclusion"
    ]) {
      expect(preview).not.toContain(field);
    }
  });

  it("给出计算口径说明与计数说明，不暴露内部占位符或行话", () => {
    expect(preview).toMatch(/怎么算的/);
    expect(preview).toMatch(/回归/);
    expect(preview).toMatch(/风格象限/);
    // 2026-12-27 起 Pro 默认不设月上限，未开通引导不再承诺「每月可分析的经理个数」上限
    expect(preview).toMatch(/同一经理再次查看不重复计数/);
    expect(preview).toMatch(/首次分析才计入/);
    expect(preview).not.toMatch(/每月\s*N/);
    expect(preview).not.toContain("命中缓存");
    expect(preview).not.toContain("腿");
    const tpl = preview.match(/<template>([\s\S]*)<\/template>/)?.[1] || "";
    expect(tpl).not.toMatch(/\*\*[^*\n]+\*\*/);
  });

  it("不出现买卖动作词（沿用跟踪强度词表）", () => {
    for (const word of ["买入", "卖出", "加仓", "减仓"]) {
      expect(preview).not.toContain(word);
    }
  });
});

describe("主组件接线：免费缩略 + 配额用完分开渲染（#4038）", () => {
  it("entitlement 分支渲染缩略预览组件，而非纯文字墙", () => {
    expect(host).toContain("DeepGatePreview");
    expect(host).toMatch(
      /<DeepGatePreview v-else-if="failure === 'entitlement'"/
    );
  });

  it("配额用完走独立分支，与未开通 / 故障分开", () => {
    expect(host).toContain("isUsageLimitExceeded");
    expect(host).toContain("quotaExceeded");
    expect(host).toMatch(/v-else-if="quotaExceeded"/);
    expect(host).toMatch(/本月经理深度分析额度已用完/);
  });
});
