/**
 * 指数衍生信号 / ETF 跟踪偏离的**接线判据**（#1944）——源码守卫。
 *
 * 这几条改回去也不会红，只能靠守卫钉住：
 * 1. 衍生信号只在指数品类渲染（挂在 ProductIndexSection 内、profile 就绪后）；
 * 2. ETF 跟踪偏离只在 ETF 品类渲染（不能给股票/指数渲染）；
 * 3. 端点 URL 带尾斜杠（conventions §2.6）且与后端一致；
 * 4. 口径不进正文：用 SectionHeader info / BasisTip（问号），不写解释性正文；
 * 5. 导航登记了「跟踪偏离」锚点（scan() 找不到标签会跳过该区块）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const sections = read("../ProductDetailSections.vue");
const indexSection = read("../ProductIndexSection.vue");
const signals = read("../ProductIndexSignals.vue");
const tracking = read("../ProductEtfTracking.vue");
const api = read("../../../../api/products/indices.ts");
const nav = read("../../composables/useProductPageNav.ts");

describe("指数衍生信号 / ETF 跟踪偏离的挂载与门控（#1944）", () => {
  it("衍生信号挂在指数资料卡内，且 profile 就绪后才挂（名录外代码不白打外部接口）", () => {
    expect(indexSection).toMatch(
      /<ProductIndexSignals\s+v-if="profile"\s+:symbol="symbol"/
    );
    expect(indexSection).toContain(
      'import ProductIndexSignals from "./ProductIndexSignals.vue"'
    );
  });

  it("ETF 跟踪偏离只在 ETF 品类渲染", () => {
    expect(sections).toMatch(
      /<ProductEtfTracking\s+v-if="product\.asset_type === ['"]etf['"]"/
    );
  });

  it("端点 URL 带尾斜杠且与后端一致", () => {
    expect(api).toContain('"/api/products/index-signals/"');
    expect(api).toContain('"/api/products/etf-tracking/"');
  });

  it("口径说明进问号，不铺页面正文", () => {
    // 衍生信号用 BasisTip；跟踪偏离用 SectionHeader 的 info
    expect(signals).toContain("BasisTip");
    expect(tracking).toContain(":info=");
    expect(signals).not.toContain("age_note");
    expect(tracking).not.toContain("age_note");
  });

  it("不可用块只给原因、不摆空壳数字", () => {
    expect(signals).toContain('v-if="erp && !erp.available"');
    expect(signals).toContain('v-if="dca && !dca.available"');
    expect(signals).toContain('v-if="trend && !trend.available"');
    expect(tracking).toContain('v-if="tracking && !tracking.available"');
  });

  it("趋势位置与衍生信号同卡渲染（不另开导航锚点），且走共享 .detail-table", () => {
    expect(signals).toContain("趋势位置");
    expect(signals).toContain("trendPositionView");
    expect(signals).toContain('class="detail-table idx-signals__table"');
    // 动量与均线同属 index-signals 端点，不另建接口
    expect(api).not.toContain("/api/products/index-trend/");
  });

  it("导航登记了「跟踪偏离」锚点（标题与 SectionHeader 逐字一致）", () => {
    expect(nav).toContain('"nav-etf-tracking": "跟踪偏离"');
    expect(tracking).toContain('title="跟踪偏离"');
  });

  it("联接层费率差与折溢价率同在事实格（缺数「—」）", () => {
    expect(tracking).toContain("联接层费率差");
    expect(tracking).toContain("折溢价率");
    expect(tracking).toContain('feeder?.gapText ?? "—"');
  });

  it("固定免责声明渲染在块尾（客观参考，非投资建议）", () => {
    expect(signals).toContain("data.disclaimer");
    expect(tracking).toContain("data.disclaimer");
  });
});
