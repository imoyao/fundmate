/**
 * 经理评分可视化改造（2026-12-22）——源码守卫。
 *
 * 改造要点：综合评分（key=overall，汇总结论）抽成顶部 KPI，不再进六边形雷达；
 * 雷达只画 6 能力并标 50% 中位虚线环；右侧明细改子弹图（背景三档带 + 中心条 +
 * 50% 中位线），与雷达同序。
 *
 * 这些都是「改回去也不会有人发现」的形态，钉成可执行判据防回退：
 * 1. 综合评分走 KPI（overall 只用于 KPI 展示），且雷达 build 明确排除 overall；
 * 2. 雷达 indicator 来自过滤后的 6 维，且有 50% 中位虚线环；
 * 3. 子弹图三档带 + 中位线 + 中心条宽度走 bulletBarPercent；
 * 4. 措辞用「上游综合评价结论」，不冒充自算。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const radar = read("../ManagerScoreRadar.vue");

describe("经理评分可视化改造（2026-12-22）", () => {
  it("综合评分抽成 KPI，措辞标明「上游综合评价结论」不冒充自算", () => {
    expect(radar).toContain("__kpi");
    expect(radar).toContain("上游综合评价结论");
    expect(radar).toContain('v-if="overall"');
  });

  it("雷达只画 6 能力：build 与 abilityDims 都排除 overall", () => {
    // 有两处过滤：computed abilityDims 与 buildRadarOption 内部
    const filterCount = (radar.match(/key !== "overall"/g) ?? []).length;
    expect(filterCount).toBeGreaterThanOrEqual(2);
  });

  it("雷达标 50% 中位虚线环（splitNumber=4，第 2 条 dashed）", () => {
    expect(radar).toMatch(/splitNumber:\s*4/);
    expect(radar).toContain('"dashed"');
  });

  it("子弹图：三档带 + 中位线 + 中心条宽度走 bulletBarPercent", () => {
    expect(radar).toContain("__bullet-band--weak");
    expect(radar).toContain("__bullet-band--mid");
    expect(radar).toContain("__bullet-band--strong");
    expect(radar).toContain("__bullet-median");
    expect(radar).toContain("bulletBarPercent(d.percent)");
    expect(radar).toContain("bulletBand(d.percent)");
  });

  it("批次分档图例说明弱/中/优口径与中位线", () => {
    expect(radar).toContain("同类中位 50%");
    expect(radar).toContain("弱 &lt;50%");
  });
});
