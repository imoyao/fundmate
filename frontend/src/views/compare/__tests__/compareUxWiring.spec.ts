import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 对比页体验升级（design §10）的接线判据。
 *
 * 这一批的问题都属于「组件写好了，但宿主没接上」或「下线只删了一半」：
 * 添加标的仍跳自选、顶部按钮只 toggle 不开弹层、Dock 只显示代码、
 * 内联经理对比目录删了但挂载/导航/barrel 还在。纯函数测试抓不到这些，
 * 故直接读源码字符串钉住接线与清理结果。
 */
const read = (relative: string) =>
  readFileSync(new URL(relative, import.meta.url), "utf8");

const comparePage = read("../index.vue");
const addDialog = read("../../../components/CompareAddDialog/index.vue");
const toggle = read("../../../components/CompareToggle/index.vue");
const dock = read("../../../components/CompareDock/index.vue");
const productSections = read(
  "../../product/components/ProductDetailSections.vue"
);
const productNav = read("../../product/composables/useProductPageNav.ts");
const productsBarrel = read("../../../api/products.ts");

describe("对比页接线（#1969 §10）", () => {
  it("添加标的走页内搜索弹层，不再跳自选页", () => {
    expect(comparePage).toContain("CompareAddDialog");
    expect(comparePage).toContain("addOpen = true");
    expect(comparePage).not.toContain("goWatchlist");
    expect(comparePage).not.toContain('router.push("/watchlist")');
  });

  it("顶部「对比」加入后打开同一个弹层，而不是只 toggle", () => {
    expect(toggle).toContain("CompareAddDialog");
    expect(toggle).toContain("dialogVisible");
    expect(toggle).toContain("rememberName");
  });

  it("弹层本身完成搜索过滤 / 写名称 / 跳转对比页", () => {
    expect(addDialog).toContain("useAssetSearch");
    expect(addDialog).toContain("filterCompareCandidates");
    expect(addDialog).toContain("rememberName");
    expect(addDialog).toContain('name: "ProductCompare"');
  });

  it("底部浮栏显示名称并可收起，不再只显示代码", () => {
    expect(dock).toContain("nameOf");
    expect(dock).toContain("compare-dock__pill");
    expect(dock).toContain("收起");
  });

  it("内联「经理横向对比」区块已下线，导航与 barrel 同步清理", () => {
    expect(productSections).not.toContain("ManagerCompareSection");
    expect(productSections).not.toContain("managerCompare/");
    expect(productNav).not.toContain("nav-manager-compare");
    expect(productsBarrel).not.toContain("products/managerCompare");
  });
});
