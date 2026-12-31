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
 * 4. 识别卡复用全局 `.facts-grid`（_detail-common.scss），不自写 label/value 网格。
 */
const src = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

const organize = src("../AddToWatchlistOrganizeFields.vue");
const identity = src(
  "../../../views/product/components/ProductIdentityCard.vue"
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

describe("产品详情识别卡：复用全局 facts-grid", () => {
  it("用 .facts-grid 网格（compact 变体），不再自写 label/value 排版", () => {
    expect(identity).toContain(
      'class="facts-grid facts-grid--compact product-detail__facts"'
    );
    expect(identity).not.toContain(".product-detail__fact-label");
    expect(identity).not.toContain(".product-detail__fact-value");
  });
});
