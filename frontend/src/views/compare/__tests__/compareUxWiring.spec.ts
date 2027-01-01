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
const comparePageScss = read("../compare-page.scss");
const blockCard = read("../components/CompareBlockCard.vue");
const compareCell = read("../components/CompareCell.vue");
const useWatchlistTable = read(
  "../../asset/watchlist/composables/useWatchlistTable.ts"
);
const columnRenderers = read("../../asset/watchlist/columnRenderers.tsx");
const tocMenu = read("../../../components/PageTocMenu/index.vue");
const pageNav = read("../../../composables/usePageNav.ts");
const compareSlots = read("../components/CompareSlots.vue");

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

  it("Dock 默认收起成胶囊、无自动收起定时器、带入场/收起动效", () => {
    // 默认收起：仅显式展开过（"0"）才展开，其余收起
    expect(dock).toContain('getItem(COLLAPSED_KEY) !== "0"');
    expect(dock).toContain("return true");
    // 无 setTimeout / setInterval：不替用户决定收起或销毁
    expect(dock).not.toContain("setTimeout");
    expect(dock).not.toContain("setInterval");
    // 入场 300ms ease-out + 展开/收起 250ms ease-in-out + 尊重减弱动效
    expect(dock).toContain("compare-dock-appear 300ms ease-out");
    expect(dock).toContain("compare-dock-fold-enter-active");
    expect(dock).toContain("250ms ease-in-out");
    expect(dock).toContain("prefers-reduced-motion");
  });

  it("自选行加入对比写产品名，移除自选按有无自选 id 而非持仓状态", () => {
    // 产品名写入篮子 names（Dock / 槽位优先显示名称）
    expect(useWatchlistTable).toContain("rememberName");
    expect(useWatchlistTable).toContain("row.display_name");
    // 解耦后移除判据 = 有无自选记录 id
    expect(columnRenderers).toContain("hasWatchlistRow = row.id != null");
    expect(columnRenderers).not.toContain("holdingBlocked");
  });

  it("内联「经理横向对比」区块已下线，导航与 barrel 同步清理", () => {
    expect(productSections).not.toContain("ManagerCompareSection");
    expect(productSections).not.toContain("managerCompare/");
    expect(productNav).not.toContain("nav-manager-compare");
    expect(productsBarrel).not.toContain("products/managerCompare");
  });

  it("页内导航复用 usePageNav + PageTocMenu，不再自造 fixed TOC", () => {
    expect(comparePage).toContain("PageTocMenu");
    expect(comparePage).toContain("usePageNav");
    expect(comparePage).not.toContain("CompareToc");
    expect(comparePage).toContain('id="nav-trend"');
  });

  it("对比页正文铺满：不再为悬浮目录留 164px 右槽", () => {
    expect(comparePageScss).not.toContain("--compare-toc-gutter");
    expect(comparePageScss).toContain(
      "padding: 0 var(--space-standard) var(--space-loose)"
    );
  });

  it("目录面板不被自身渲染引起的重扫关掉，重扫内容不变不换 items 引用", () => {
    expect(tocMenu).toContain("useTocMenuOpen");
    expect(tocMenu).toContain("watch(itemsKey");
    expect(tocMenu).not.toContain("() => props.items");
    expect(pageNav).toContain("sameNavItems(items.value, next)");
  });

  it("切区间只请求走势增量，不触发整页骨架与双请求", () => {
    expect(comparePage).toContain("getProductCompareTrend");
    expect(comparePage).toContain("trendLoading");
    expect(comparePage).toMatch(
      /watch\(\s*\(\) => \[kind\.value, symbols\.value\.join\(","\)\]/
    );
    expect(comparePage).toMatch(
      /async function onRangeChange[\s\S]*?getProductCompareTrend/
    );
  });

  it("吸顶名称行与表格共享列宽变量，不再 26% + flex 错位", () => {
    expect(comparePageScss).toContain("--compare-label-col");
    expect(comparePageScss).toMatch(
      /repeat\(\s*var\(--compare-cols, 5\),\s*minmax\(0, 1fr\)\s*\)/
    );
    expect(blockCard).toContain("width: var(--compare-label-col");
    expect(blockCard).not.toContain("width: 26%");
  });

  it("分位表头明示「同类分位」，绝对值退为「实际 …」参考行", () => {
    expect(blockCard).toContain("同类分位");
    expect(comparePage).toContain("按同类分位比较");
    expect(compareCell).toContain("实际 {{ reference }}");
  });

  it("经理槽位单行「姓名 · 公司」，公司 400 字重弱化；有 code 的品类仍两行", () => {
    expect(compareSlots).toContain("compare-slot__type");
    expect(compareSlots).toContain('v-if="!col.code && col.type_label"');
    expect(compareSlots).toMatch(
      /v-if="col\.code"\s+class="compare-slot__meta"/
    );
    expect(compareSlots).toMatch(
      /\.compare-slot__type\s*\{[^}]*font-weight:\s*400/
    );
    expect(compareSlots).toContain(".compare-slot--inline .compare-slot__name");
    expect(compareSlots).toMatch(
      /\.compare-slot__name\s*\{[^}]*font-weight:\s*500/
    );
  });

  it("持仓股票与现任经理走新标签页内链（个股路由收口 stockDetailRoute）", () => {
    expect(compareCell).toContain('target="_blank"');
    expect(compareCell).toContain("stockDetailRoute");
    expect(compareCell).toContain("part.sub");
    expect(compareCell).toContain("part.items");
  });
});
