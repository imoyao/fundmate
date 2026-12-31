/**
 * 深度分析 UI 第二轮判据（2026-12-31）：
 * 1. 风格适应标题缩短、只标「最适应」一格，不臆造不适应阈值；
 * 2. 规模稀释与资金流图与表同源同段、图上直接读数并双向联动。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { bestQuadrantKey, scaleTrendGeometry } from "../deepModel";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const cell = (key: string, mean_excess: number | null, months = 12) => ({
  key,
  label: key,
  mean_excess,
  win_rate: 60,
  months
});

describe("风格适应：只标高适应，不臆造不适应阈值", () => {
  it("样本充足且超额为正时取最高者", () => {
    expect(
      bestQuadrantKey([
        cell("small-growth", 0.4),
        cell("small-value", 1.72),
        cell("large-growth", -0.2),
        cell("large-value", 0.9)
      ])
    ).toBe("small-value");
  });

  it("样本不足或全为负超额时不标，避免把逸事/跑输包装成适应", () => {
    expect(bestQuadrantKey([cell("sparse", 3.5, 2), cell("neg", -1)])).toBe(
      null
    );
    expect(bestQuadrantKey([cell("a", -0.1), cell("b", -0.9)])).toBeNull();
  });

  it("组件标题缩短并用色块标最适应格", () => {
    const src = read("../deep/DeepQuadrant.vue");
    expect(src).toContain(">风格适应<");
    expect(src).not.toContain("风格环境适应性");
    expect(src).toContain("is-best");
    expect(src).toContain('v-if="cell.key === bestKey"');
    expect(src).not.toContain("worstKey");
  });
});

describe("规模图与表格：同源同段、图上直接读数", () => {
  it("标注坐标与柱顶/α 圆点严格同源", () => {
    const g = scaleTrendGeometry(
      [
        { net_assets: 2, rolling_alpha_annual: null },
        { net_assets: 4, rolling_alpha_annual: 8 },
        { net_assets: 3, rolling_alpha_annual: -5 }
      ],
      600,
      172
    );
    expect(g.labels).toHaveLength(3);
    expect(g.labels[0].alphaY).toBeNull();
    expect(g.labels[1].cx).toBeCloseTo(
      g.assets[1].x + g.assets[1].width / 2,
      1
    );
    expect(g.labels[1].alphaY).toBeCloseTo(g.alphaDots[0].y, 1);
    expect(g.labels[2].alphaY).toBeCloseTo(g.alphaDots[1].y, 1);
  });

  it("图与表消费同一段 visible，图上数字与选中行联动", () => {
    const src = read("../deep/DeepScaleTrend.vue");
    expect(src).toContain(
      "const visible = computed(() => plotted.value.slice(-VISIBLE_QUARTERS))"
    );
    expect(src).toContain("geometry.labels");
    expect(src).toContain("dstrend__num");
    expect(src).toContain("activeIndex");
    expect(src).not.toContain("const recent = computed");
  });
});
