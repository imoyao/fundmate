/**
 * 可转债详情区块的**接线判据**（#1875）——源码守卫。
 *
 * 这几条都是「改回去也不会有人发现」的形态：
 *
 * 1. 区块只在 `asset_type === 'bond'` 渲染（债券块不能给基金/股票渲染）；
 * 2. 「无数据时整块不渲染」由容器上的 `v-if="profile"` 承担——删了它，
 *    失败时页面上会多出一张空框（验收明文禁止）；
 * 3. 两张卡的门控是「条款卡看 hasClauseCard、下修卡看 hasAdjustCard」——
 *    不能改成无条件渲染（那正是「留空框」）；
 * 4. 端点 URL 是 `/api/products/bond-profile/`（尾斜杠，conventions §2.6）；
 * 5. 导航标签与容器语义一致（页面目录里能看到这两块）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const sections = read("../ProductDetailSections.vue");
const container = read("../ProductBondSections.vue");
const clause = read("../ProductBondClauseSection.vue");
const adjust = read("../ProductBondAdjustSection.vue");
const api = read("../../../../api/products/bond.ts");
const nav = read("../../composables/useProductPageNav.ts");

describe("可转债区块的挂载与门控（#1875）", () => {
  it("区块只在可转债品类渲染（按 product.asset_type 门控）", () => {
    expect(sections).toMatch(
      /<ProductBondSections[\s\S]*?v-if="product\.asset_type === ['"]bond['"]"/
    );
  });

  it("容器在 profile 为空时整块不渲染（无数据不留空框）", () => {
    expect(container).toMatch(/<div v-if="profile"[^>]*class="product-bond"/);
  });

  it("两张卡各自门控：条款卡 hasClauseCard / 下修卡 hasAdjustCard", () => {
    expect(container).toMatch(
      /<ProductBondClauseSection\s+v-if="hasClauseCard\(profile\)"/
    );
    expect(container).toMatch(
      /<ProductBondAdjustSection[\s\S]*?v-if="hasAdjustCard\(profile\.adjust\)"/
    );
  });

  it("下修历史表只在有行时渲染表格；空态走三态文案（不留空表）", () => {
    expect(adjust).toContain(`v-if="state === 'rows'"`);
    expect(adjust).toContain("ADJUST_EMPTY_TEXT");
    // 「未回填 ≠ 无下修」：空态必须来自 adjustViewState（三态），不能写死一句
    expect(adjust).toContain("adjustViewState");
  });

  it("条款原文块按 hasClauseText 门控（null / 空串不渲染原文块）", () => {
    expect(clause).toContain('v-if="hasClauseText(profile)"');
  });

  it("口径说明走问号悬停（BasisTip），不铺解释文字", () => {
    expect(clause).toContain("BasisTip");
    expect(adjust).toContain("BasisTip");
  });

  it("价格走 formatPrice(…, 'bond')（3 位），组件里不自写 toFixed", () => {
    expect(clause).not.toMatch(/toFixed\(/);
    expect(adjust).not.toMatch(/toFixed\(/);
  });

  it("端点 URL 带尾斜杠（conventions §2.6）", () => {
    expect(api).toContain('"/api/products/bond-profile/"');
  });

  it("页内导航登记了「条款与下修」入口（与导航的 nav-bond 不冲突）", () => {
    expect(nav).toContain('"nav-bond-clause"');
    expect(sections).toContain('id="nav-bond-clause"');
  });
});

/**
 * 与设计稿（#1875 `bond-detail.html`）对齐的三处**落地细节**——都是「改回去也不会红」的形态：
 *
 * 1. 警示徽章底 / 边取柔底两档 `-10` / `-30`（不是 `-20` + `-ink` 实线框）；
 * 2. 下修历史表首列横向常驻（sticky + left:0，带 sticky-table-allow 说明）；
 * 3. 下修后转股价带弱色 `→` 前缀（「下修前 → 后」方向提示）。
 */
describe("与设计稿对齐的三处细节（#1875 复核回改）", () => {
  it("警示徽章用柔底 -10 / 描边 -30，不拿 -ink 画边框", () => {
    expect(clause).toMatch(
      /\.bond-clause__badge\.is-urgent\s*\{[^}]*background:\s*var\(--color-warning-10\)[^}]*border-color:\s*var\(--color-warning-30\)/
    );
    expect(clause).not.toMatch(/border-color:\s*var\(--color-warning-ink\)/);
    expect(clause).toMatch(/color:\s*var\(--color-warning-ink\)/);
  });

  it("警示徽章不折行（375px 下不把「13 / 15 天」拆出孤字）", () => {
    expect(clause).toMatch(
      /\.bond-clause__badge\s*\{[^}]*white-space:\s*nowrap/
    );
  });

  it("下修历史表首列 sticky 常驻，且按守卫口径带 sticky-table-allow 说明", () => {
    expect(adjust).toMatch(
      /\.bond-adjust__table\s+(?:th|td):first-child[\s\S]{0,200}position:\s*sticky/
    );
    expect(adjust).toContain("left: 0");
    expect(adjust).toContain("sticky-table-allow");
  });

  it("下修后列带弱色 → 前缀（方向提示），且只在有值时出现", () => {
    expect(adjust).toContain("bond-adjust__arrow");
    expect(adjust).toContain("→");
    expect(adjust).toMatch(
      /v-if="row\.convert_price_after != null"[\s\S]{0,120}bond-adjust__arrow/
    );
  });
});
