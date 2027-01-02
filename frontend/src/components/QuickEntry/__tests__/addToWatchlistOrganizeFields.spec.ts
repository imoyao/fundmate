import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 「添加自选」归组区的交互与规范判据（2026-12-25 用户截图反馈）。
 *
 * 读源码字符串而非渲染断言，钉的是四个「改回旧写法也不会报错、只会在真机上复发」的点：
 * 1. EP 2.14 的 `reserveKeyword` 默认 **true**（select.mjs:165），多选过滤选中后
 *    搜索词留在输入框；旧代码写 `el.query = ""` 是 EP 2.x 旧 API（现为
 *    `states.inputValue`），于是出现「医药 × 医药」重复显示。必须显式关掉。
 * 2. 分组 / 标签两个 select 用同一套 flex 几何，下拉宽度才一致。
 * 3. 行内「+」不再自写 32×32 正圆，交回全局 `el-button--small`（32px 高 / 胶囊圆角，见 #4106）。
 * 4. 详情页概览卡事实网格是纯文字（label 上 / 值下，格内不套底色与边框，见 2027-01 首屏重构）。
 */
const src = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

const organize = src("../AddToWatchlistOrganizeFields.vue");
const identity = src(
  "../../../views/product/components/ProductIdentityCard.vue"
);
const overviewFacts = src(
  "../../../views/product/components/overviewSection/OverviewFactsGrid.vue"
);

describe("添加自选归组区：空搜索词与统一几何", () => {
  it("分组与标签都关闭 reserveKeyword，且不再写 EP 内部 query/visible", () => {
    expect(organize.match(/:reserve-keyword="false"/g)).toHaveLength(2);
    expect(organize).not.toMatch(/\.query\s*=/);
    expect(organize).not.toMatch(/\.visible\s*=/);
  });

  it("两个 select 用同一套 flex 几何，行容器也一致", () => {
    expect(organize.match(/class="flex-1 min-w-0/g)).toHaveLength(2);
    expect(
      organize.match(/<div class="flex items-center gap-2">\s*<el-select/g)
    ).toHaveLength(2);
  });

  it("行内「+」不自写圆角与高度，沿用全局按钮基线", () => {
    const btn = organize.match(/\.inline-add-btn\s*\{([^}]*)\}/)?.[1] ?? "";
    expect(btn).toContain("width: 32px");
    expect(btn).not.toContain("border-radius");
    expect(btn).not.toContain("height:");
  });

  it("标签多时可折叠并提示总数，已选前置", () => {
    expect(organize).toContain("collapse-tags");
    expect(organize).toContain("sortedTags");
    expect(organize).toContain("tag-select__footer");
  });
});

describe("产品详情概览卡：事实网格是纯文字（无嵌套底色块）", () => {
  it("概览卡由指标带 / 事实网格 / 诊断条三件组成，不再复用全局 facts-grid", () => {
    // 2027-01 首屏重构：旧识别卡四格灰字 + 自写 facts-grid 被新概览卡取代
    expect(identity).toContain("OverviewMetricBand");
    expect(identity).toContain("OverviewFactsGrid");
    expect(identity).toContain("OverviewDiagnosisStrip");
    expect(identity).not.toContain("facts-grid facts-grid--compact");
    expect(identity).not.toContain(".product-detail__fact-label");
    expect(identity).not.toContain(".product-detail__fact-value");
  });

  it("事实格 label 在上 / 值在下，格内不套 background / border / border-radius", () => {
    // 用户反馈：事实项嵌套加深底色块是多出来的层级边界，卡片内只保留一层边界
    expect(overviewFacts).toContain('class="ov-facts"');
    expect(overviewFacts).toContain(".ov-fact__label");
    expect(overviewFacts).toContain(".ov-fact__value");
    const start = overviewFacts.indexOf(".ov-fact {");
    const end = overviewFacts.indexOf(".ov-fact__label");
    expect(start).toBeGreaterThan(-1);
    const factBlock = overviewFacts.slice(start, end);
    expect(factBlock).not.toContain("background");
    expect(factBlock).not.toContain("border");
    expect(factBlock).not.toContain("border-radius");
  });
});
