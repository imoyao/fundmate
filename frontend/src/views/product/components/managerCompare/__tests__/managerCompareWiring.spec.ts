/**
 * 经理横向对比的接线判据（#1945）——源码守卫。
 *
 * 这几条都是「改回去也不会有人发现」的形态：
 * 1. 区块只在 `asset_type === 'manager'` 挂载（别的品类不该长这块）；
 * 2. 端点 URL 是 `/api/products/manager-compare/`（尾斜杠，conventions §2.6）；
 * 3. 人数区间（2–4）在后端判、前端只拦在发请求之前，不静默截断；
 * 4. 口径说明走问号（BasisTip / SectionHeader.info），不铺正文；
 * 5. 不出现「胜出 / 推荐 / 该换谁」这类方向性结论字段。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const sections = read("../../ProductDetailSections.vue");
const section = read("../ManagerCompareSection.vue");
const api = read("../../../../../api/products/managerCompare.ts");
const picker = read("../ManagerComparePicker.vue");
const nav = read("../../../composables/useProductPageNav.ts");
const strip = (t: string) =>
  t.replace(/\/\*[\s\S]*?\*\//g, "").replace(/<!--[\s\S]*?-->/g, "");

const sectionCode = strip(section);
const pickerCode = strip(picker);

describe("经理横向对比的挂载与门控（#1945）", () => {
  it("区块只在经理品类渲染（按 product.asset_type 门控）", () => {
    expect(sections).toMatch(
      /<ManagerCompareSection[\s\S]*?v-if="product\.asset_type === ['"]manager['"]"/
    );
  });

  it("端点走尾部斜杠的 /api/products/manager-compare/", () => {
    expect(api).toContain('"/api/products/manager-compare/"');
  });

  it("选人数上限 4：达上限时选择器禁用并给一句提示", () => {
    expect(sectionCode).toContain("MAX_MANAGERS");
    expect(pickerCode).toContain(':disabled="props.full"');
    expect(pickerCode).toContain("最多同时对比");
  });

  it("搜索走全局聚合入口 useAssetSearch，并只取 manager 品类", () => {
    expect(pickerCode).toContain("useAssetSearch");
    expect(pickerCode).toContain('item.type === "manager"');
  });

  it("口径说明走 SectionHeader.info / BasisTip，不铺正文", () => {
    expect(sectionCode).toContain("HEADER_INFO");
    expect(sectionCode).toContain(':info="HEADER_INFO"');
  });

  it("不出现方向性结论措辞（D112 合规边界）", () => {
    for (const banned of ["胜出", "推荐买入", "该换", "更好的经理"]) {
      expect(sectionCode).not.toContain(banned);
    }
  });

  it("页内导航登记了 nav-manager-compare，标签与区块标题一致", () => {
    expect(nav).toContain('"nav-manager-compare": "经理横向对比"');
    expect(sectionCode).toContain('title="经理横向对比"');
  });

  it("失败态留在原地并可重试（不把区块藏掉）", () => {
    expect(sectionCode).toContain('role="alert"');
    expect(sectionCode).toContain("重试");
  });
});
