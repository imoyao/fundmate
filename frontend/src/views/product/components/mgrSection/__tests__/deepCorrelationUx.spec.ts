/**
 * 经理页「在管基金同质性」重构 + 口径说明归位判据（2026-12-25）。
 *
 * 退化形态：
 * 1. 同质性退回裸基金代码对，或只截断显示前 6 对；
 * 2. 表格下方重新长出常驻口径脚注（应该是表头 / 标题 ⓘ 悬停）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

describe("在管基金同质性 UX", () => {
  const corr = read("../deep/DeepCorrelation.vue");

  it("显示基金名称、支持矩阵/列表双视图，不露裸代码对", () => {
    expect(corr).toContain("buildCorrelationMatrixView");
    expect(corr).toContain("SegmentedControl");
    expect(corr).toContain("fund.name");
    expect(corr).not.toContain("pair.a }} / {{ pair.b");
    expect(corr).not.toContain("另有 {{ hidden }} 对未展示");
  });

  it("口径解释走 BasisTip 悬停，不在表格下方铺常驻文字", () => {
    expect(corr).toContain("BasisTip");
    expect(corr).toContain("share_class_groups");
    expect(corr).toContain("TITLE_BASIS");
    expect(corr).not.toMatch(/<p[^>]*>[^<]*相关系数高说明/);
  });
});

describe("经理页口径说明归位", () => {
  it("规模/滚动 α/净流入与持仓穿透口径都不再常驻表格下方", () => {
    const trend = read("../deep/DeepScaleTrend.vue");
    const scale = read("../deep/DeepScale.vue");
    const holdings = read("../deep/DeepHoldings.vue");
    expect(trend).toContain("BasisTip");
    expect(trend).not.toContain("block.basis }}");
    expect(scale).toContain("BasisTip");
    expect(scale).not.toContain("block.basis ||");
    expect(holdings).toContain("basis_note");
    expect(holdings).not.toContain("{{ block.basis_note }}");
    expect(holdings).not.toContain("{{ block.concentration_note }}");
  });
});
