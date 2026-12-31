/**
 * 深度分析去复读与规模图起点判据（2026-12-31）。
 *
 * 退化形态：
 * 1. 规模图把「滚动窗口不足算不出 α」的前几期一起画进横轴，折线悬在右半边；
 * 2. α 圆点另算一套坐标，与折线脱节或漏点；
 * 3. 改判条件把上方四张判据卡的 ✓ 再渲染一遍；
 * 4. 结论带把 `4/4 可评估` 和免责声明常驻在主卡位。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { scaleTrendGeometry } from "../deepModel";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

describe("规模与滚动 α 图：起点与圆点同源", () => {
  it("每个有 α 的报告期都有且仅有一个圆点，坐标与折线端点一致", () => {
    const g = scaleTrendGeometry(
      [
        { net_assets: 2, rolling_alpha_annual: null },
        { net_assets: 3, rolling_alpha_annual: 12 },
        { net_assets: 4, rolling_alpha_annual: 8 }
      ],
      600,
      150
    );
    expect(g.alphaDots).toHaveLength(2);
    expect(g.alphaSegments).toHaveLength(1);
    const first = g.alphaSegments[0].match(/^M([\d.]+),([\d.]+)/);
    expect(first).not.toBeNull();
    expect(g.alphaDots[0].x).toBeCloseTo(Number(first![1]), 1);
    expect(g.alphaDots[0].y).toBeCloseTo(Number(first![2]), 1);
  });

  it("组件从首个有 α 的报告期起画，圆点直接消费几何结果", () => {
    const trend = read("../deep/DeepScaleTrend.vue");
    expect(trend).toContain("alpha_available");
    expect(trend).toContain("all.slice(first)");
    expect(trend).toContain("geometry.alphaDots");
    expect(trend).not.toContain("const alphaDots = computed");
  });
});

describe("结论与改判条件：事实只出现一次", () => {
  it("结论带覆盖率只在存在缺口时显示，免责声明不占主卡位", () => {
    const conclusion = read("../deep/DeepConclusion.vue");
    expect(conclusion).toContain('v-if="hasDataGap"');
    expect(conclusion).not.toContain("档位是跟踪强度");
  });

  it("改判条件不再重放已满足判据列表与覆盖率", () => {
    const review = read("../deep/DeepReviewConditions.vue");
    expect(review).not.toContain("downgrade.signals.length");
    expect(review).not.toContain("drev__coverage");
    expect(review).not.toContain("anchor_note");
  });
});
