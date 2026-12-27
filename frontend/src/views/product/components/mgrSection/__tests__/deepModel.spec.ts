/**
 * 深度分析展示判定（`deepModel`）。
 *
 * 钉的是**口径方向**，不是格式细节。三条最贵的：
 *
 * 1. α 的「显著」是后端算好的，前端只做三态映射——`t=1.9 且 α=+15%` 不许显示成显著；
 * 2. β 条从 **0 中线**向两侧延伸，不是从最小值归一（否则 −0.05 看起来像半格暴露）；
 * 3. 相关性是**强度不是好坏**，分档阈值决定用户读到「买一只就够」还是「挂名」。
 */
import { describe, expect, it } from "vitest";
import type {
  ManagerAttributionBlock,
  ManagerQuadrantCell
} from "@/api/products";
import {
  MIN_QUADRANT_MONTHS,
  alphaTone,
  alphaToneText,
  betaBarPercent,
  betaMaxAbs,
  buildCorrelationMatrixView,
  concentrationBarPercent,
  corrCellText,
  corrTone,
  corrToneLabel,
  excessColorVar,
  pctText,
  quadrantSparse,
  scaleTrendGeometry,
  suggestionText,
  tierLabel,
  tierSourceLabel
} from "../deepModel";

const _attr = (
  over: Partial<ManagerAttributionBlock> = {}
): ManagerAttributionBlock => ({
  available: true,
  alpha_annual: 10,
  alpha_t: 3,
  significant: true,
  ...over
});

describe("tier", () => {
  it("maps keys to Chinese labels and keeps unknown as-is", () => {
    expect(tierLabel("large")).toBe("大盘");
    expect(tierLabel("micro")).toBe("微盘");
    expect(tierLabel(null)).toBe("—");
  });

  it("distinguishes user-specified from data-inferred", () => {
    // 这条是产品底线：用户看到「小盘」必须知道是算的还是他指定的
    expect(tierSourceLabel("user")).toBe("你指定");
    expect(tierSourceLabel("data")).toBe("数据判定");
    expect(tierSourceLabel(undefined)).toBe("未判定");
  });

  it("suggestion text carries confidence only when evidence is weak", () => {
    expect(suggestionText(59.48, false)).toBe("证据偏弱（59.48%）");
    expect(suggestionText(72, true)).toBe("证据充分");
    expect(suggestionText(null, false, "A 股仓位不足")).toBe("A 股仓位不足");
  });
});

describe("alpha tone", () => {
  it("requires both significance and positive alpha", () => {
    expect(alphaTone(_attr())).toBe("positive");
    // 显著为负：α 与 t 必须同号（α=-8 配 t=+3 是自相矛盾的夹具，不是真实形态）
    expect(alphaTone(_attr({ alpha_annual: -8, alpha_t: -3 }))).toBe(
      "negative"
    );
    // 高 α 但 t 不显著 → flat（这就是黄飙的真实形态：+10.49% 但 t=0.94）
    expect(alphaTone(_attr({ alpha_annual: 10.49, alpha_t: 0.94 }))).toBe(
      "flat"
    );
    expect(alphaToneText(_attr({ alpha_annual: 10.49, alpha_t: 0.94 }))).toBe(
      "超额不显著"
    );
  });

  it("unavailable block is flat, never positive", () => {
    expect(alphaTone({ available: false })).toBe("flat");
    expect(alphaTone(null)).toBe("flat");
  });
});

describe("beta bar", () => {
  it("extends from the zero midline, not from maxAbs offset", () => {
    const maxAbs = 1;
    expect(betaBarPercent(0.5, maxAbs)).toBe(25); // 半格 = 50% 的一半
    expect(betaBarPercent(-0.5, maxAbs)).toBe(25);
    expect(betaBarPercent(0, maxAbs)).toBe(0);
  });

  it("clamps to half width so a bar can never cross the midline", () => {
    expect(betaBarPercent(2, 1)).toBe(50);
  });

  it("maxAbs ignores non-finite values", () => {
    expect(betaMaxAbs({ a: 0.3, b: -0.9, c: Number.NaN })).toBe(0.9);
    expect(betaMaxAbs(null)).toBe(0);
  });
});

describe("quadrant", () => {
  const cell = (months: number): ManagerQuadrantCell => ({
    key: "growth_small",
    label: "成长 + 小盘",
    months,
    mean_excess: 4.24,
    win_rate: 77.8
  });

  it("marks sparse cells instead of drawing them like normal ones", () => {
    expect(quadrantSparse(cell(MIN_QUADRANT_MONTHS - 1))).toBe(true);
    expect(quadrantSparse(cell(MIN_QUADRANT_MONTHS))).toBe(false);
    expect(quadrantSparse(null)).toBe(true);
  });

  it("excess colour follows rise/fall and treats zero as rise", () => {
    expect(excessColorVar(1)).toBe("var(--color-rise-ink)");
    expect(excessColorVar(-1)).toBe("var(--color-fall-ink)");
    expect(excessColorVar(0)).toBe("var(--color-rise-ink)");
    expect(excessColorVar(null)).toBeUndefined();
  });
});

describe("correlation", () => {
  it("bands by strength, not by good/bad", () => {
    expect(corrTone(0.95)).toBe("high");
    expect(corrTone(0.75)).toBe("mid");
    expect(corrTone(0.4)).toBe("low");
    expect(corrTone(null)).toBeNull();
  });

  it("labels say what the number means for the holder", () => {
    expect(corrToneLabel(0.95)).toBe("高度同质");
    expect(corrToneLabel(0.4)).toBe("差异明显");
    expect(corrToneLabel(null)).toBe("样本不足");
  });

  it("keeps the number but flags short samples", () => {
    // 数值照给、标注照加：「算出来不显示是浪费，显示了不标注是误导」
    expect(
      corrCellText({
        a: "A",
        b: "B",
        corr: 0.8123,
        days: 30,
        sample_short: true
      })
    ).toBe("0.81（样本不足）");
    expect(
      corrCellText({
        a: "A",
        b: "B",
        corr: 0.8123,
        days: 300,
        sample_short: false
      })
    ).toBe("0.81");
    expect(corrCellText(null)).toBe("—");
  });

  it("builds a symmetric named matrix from upper-triangle pairs", () => {
    const view = buildCorrelationMatrixView({
      available: true,
      funds: [
        { code: "004683", name: "建信高端医疗股票A" },
        { code: "000547", name: "建信健康民生混合A" },
        { code: "008923", name: "建信医疗健康行业股票A" }
      ],
      pairs: [
        { a: "004683", b: "000547", corr: 0.65, days: 120, sample_short: true },
        {
          a: "004683",
          b: "008923",
          corr: 0.91,
          days: 260,
          sample_short: false
        },
        { a: "000547", b: "008923", corr: 0.42, days: 260, sample_short: false }
      ]
    });
    expect(view.funds.map(f => f.name)).toEqual([
      "建信高端医疗股票A",
      "建信健康民生混合A",
      "建信医疗健康行业股票A"
    ]);
    expect(view.rows[0].cells[0].text).toBe("—");
    expect(view.rows[0].cells[1].text).toBe("0.65†");
    expect(view.rows[1].cells[0].text).toBe("0.65†");
    expect(view.rows[0].cells[1].title).toContain(
      "建信高端医疗股票A 与 建信健康民生混合A"
    );
    expect(view.pairs[0].nameA).toBe("建信高端医疗股票A");
    expect(view.pairs[0].corr).toBe(0.91);
    expect(view.pairs[2].strength).toBe("差异明显");
  });

  it("falls back to codes when backend omits names", () => {
    const view = buildCorrelationMatrixView({
      available: true,
      codes: ["000001", "000002"],
      pairs: [
        { a: "000001", b: "000002", corr: 0.8, days: 300, sample_short: false }
      ]
    });
    expect(view.funds.map(f => f.name)).toEqual(["000001", "000002"]);
  });
});

describe("pctText", () => {
  it("treats input as percent already (后端给百分数)", () => {
    // 若前端再 ×100，10.49 会变成 1049%——这条就是防那件事
    expect(pctText(10.49)).toBe("10.49%");
    expect(pctText(10.49, 2, true)).toBe("+10.49%");
    expect(pctText(-5.76)).toBe("-5.76%");
    expect(pctText(null)).toBe("—");
  });
});

describe("scaleTrendGeometry", () => {
  it("bars start from zero baseline, not from the minimum", () => {
    const g = scaleTrendGeometry([
      { net_assets: 2, rolling_alpha_annual: 0 },
      { net_assets: 8, rolling_alpha_annual: 0 }
    ]);
    expect(g.maxAssets).toBe(8);
    expect(g.assets[0].height).toBeCloseTo(g.assets[1].height / 4, 5);
    expect(g.assets[0].y + g.assets[0].height).toBeCloseTo(
      g.assets[1].y + g.assets[1].height,
      5
    );
  });

  it("alpha polyline is symmetric around the zero midline", () => {
    const g = scaleTrendGeometry([
      { net_assets: 1, rolling_alpha_annual: -5 },
      { net_assets: 1, rolling_alpha_annual: 5 }
    ]);
    expect(g.alphaSegments).toHaveLength(1);
    const ys =
      g.alphaSegments[0].match(/,(\d+\.\d+)/g)?.map(s => Number(s.slice(1))) ??
      [];
    expect(ys).toHaveLength(2);
    expect((ys[0] + ys[1]) / 2).toBeCloseTo(g.zeroY, 1);
  });

  it("breaks the polyline across missing alpha points instead of interpolating", () => {
    const g = scaleTrendGeometry([
      { net_assets: 1, rolling_alpha_annual: 2 },
      { net_assets: 2, rolling_alpha_annual: null },
      { net_assets: 3, rolling_alpha_annual: 3 }
    ]);
    expect(g.alphaSegments).toHaveLength(0); // 每段只有一个点，不成线
  });
});

/**
 * 集中度条形宽度（#4041）。
 *
 * 这条图的语义是「同一只基金自己随报告期的变化」，所以 max 只在本次序列内取；
 * 若改成按 100% 净值归一，10~40% 的前十大合计会全挤成一小截，趋势差别看不见。
 */
describe("concentrationBarPercent", () => {
  it("以本段最大值为满格", () => {
    expect(concentrationBarPercent(28.6, 33.73)).toBe(85);
    expect(concentrationBarPercent(33.73, 33.73)).toBe(100);
  });

  it("缺失值给 0（不画柱子），不返回 NaN", () => {
    expect(concentrationBarPercent(null, 33.73)).toBe(0);
    expect(concentrationBarPercent(undefined, 33.73)).toBe(0);
    expect(Number.isNaN(concentrationBarPercent(NaN, 33.73))).toBe(false);
  });

  it("最小值保底 2%，避免出现「有数据却看不见」的空柱", () => {
    expect(concentrationBarPercent(0.1, 40)).toBe(2);
  });

  it("max 缺失或为 0 时退化为 1，不抛除零", () => {
    expect(concentrationBarPercent(10, 0)).toBe(100);
    expect(Number.isFinite(concentrationBarPercent(10, null))).toBe(true);
  });
});
