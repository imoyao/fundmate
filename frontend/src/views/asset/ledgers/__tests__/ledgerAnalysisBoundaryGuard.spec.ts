/**
 * 账户详情页 IA 边界守卫（#2739 锚点契约 + 2026-12-16 分析归复盘）。
 *
 * 2026-12-16 起账户详情只回答「现在是什么」：账本概览 / 类现金 / 资产明细 /
 * 持仓明细 / 交易记录 / 配置。时间序列分析（资金流动 / 收益日历 / 收益归因 /
 * 持仓结构 / 穿透 / 清仓复盘）统一归投资复盘，页头用**带账户档的深链**过去：
 * `/analysis?scope=ledger&scope_id=<id>` —— 点开即本账户口径，不用再下拉选一次。
 *
 * 钉住三件改回去也不会有人发现的事：
 * 1. 分析块不许回潮到账户详情（同一份数据在两个容器各渲染一次 = 口径漂移风险）；
 * 2. 深链必须真的带 scope / scope_id（只跳到 /analysis 会退回家庭档，等于没链）；
 * 3. 页内锚点与标签仍一一对应，标签与 SectionHeader 标题逐字一致。
 *
 * 判据纪律：断言**模板绑定**与**路由 query**，不认标识符出现过；锚点按集合相等判。
 * 源码断言不挂载组件（vitest 跑在 node 环境，既有同类守卫即此范式）。
 */
import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

/** 本页仍会渲染的区块（分析类已迁出，不纳入锚点扫描）。 */
const PAGE_FILES = [
  "../detail.vue",
  "../components/LedgerDetailOverview.vue",
  "../components/LedgerCashLikeCard.vue",
  "../components/LedgerAssetList.vue",
  "../components/LedgerSyncStrip.vue"
];

/** 区块标题所在处（含共享面板）——标签必须与这里的 SectionHeader 标题逐字一致。 */
const TITLE_FILES = [
  ...PAGE_FILES,
  "../../../../components/PositionStructurePanel/index.vue",
  "../../../../components/PenetrationPanel/index.vue",
  "../../../../components/PnlCalendar/index.vue",
  "../../../../components/PnlAttribution/index.vue",
  "../../../../components/CashFlowPanel/index.vue"
];

const pageSources = PAGE_FILES.map(read);
const titleSources = TITLE_FILES.map(read);

const detail = read("../detail.vue");
const header = read("../components/LedgerDetailHeader.vue");
const overview = read("../components/LedgerDetailOverview.vue");
const cashLike = read("../components/LedgerCashLikeCard.vue");
const detailComposable = read("../../../../composables/useLedgerDetail.ts");

/** 本页全部 nav-* 锚点（模板里的 id= 与 anchor-id= 两种写法都算）。 */
function collectAnchors(): string[] {
  const out = new Set<string>();
  for (const src of pageSources) {
    for (const m of src.matchAll(/\bid="(nav-[a-z-]+)"/g)) out.add(m[1]);
    for (const m of src.matchAll(/\banchor-id="(nav-[a-z-]+)"/g)) out.add(m[1]);
  }
  return [...out].sort();
}

/** 去掉 HTML 注释：注释里提到「规划中」是**说明历史**，不是占位卡。 */
const stripComments = (src: string) => src.replace(/<!--[\s\S]*?-->/g, "");

/** 页内导航的「锚点 → 标签」映射（usePageNav 的 labels）。 */
function collectLabels(): Map<string, string> {
  const map = new Map<string, string>();
  const block = detail.match(/NAV_LABELS[^=]*=\s*\{([\s\S]*?)\n\};/);
  expect(block, "detail.vue 里找不到 NAV_LABELS 映射").not.toBeNull();
  for (const m of block![1].matchAll(/"(nav-[a-z-]+)":\s*"([^"]+)"/g)) {
    map.set(m[1], m[2]);
  }
  return map;
}

describe("账户详情 × 投资复盘 IA 边界", () => {
  it("占位卡不许回来：页内不再出现「规划中 / 敬请期待」", () => {
    const dir = fileURLToPath(new URL("../", import.meta.url));
    for (const file of readdirSync(dir)) {
      if (!file.endsWith(".vue")) continue;
      const src = stripComments(readFileSync(join(dir, file), "utf-8"));
      expect(src, `${file} 仍写着占位文案`).not.toContain("敬请期待");
      expect(src, `${file} 仍写着占位文案`).not.toContain("规划中");
    }
    expect(stripComments(overview)).not.toContain("敬请期待");
    expect(stripComments(overview)).not.toContain("规划中");
  });

  it("时间序列分析块不许回潮到账户详情", () => {
    const body = stripComments(detail);
    for (const tag of [
      "CashFlowPanel",
      "PnlCalendar",
      "PnlAttribution",
      "LedgerDepthAnalysis",
      "LedgerDetailClearedSection"
    ]) {
      expect(body, `detail.vue 又渲染了 ${tag}`).not.toMatch(
        new RegExp(`<${tag}\\b`)
      );
    }
  });

  it("页头深链带账户档：到复盘即本账户口径，不再下拉选一次", () => {
    expect(header).toMatch(/data-action="view-analysis"/);
    expect(header).toMatch(/path:\s*"\/analysis"/);
    expect(header).toMatch(/scope:\s*"ledger"/);
    expect(header).toMatch(/scope_id:\s*String\(p\.ledgerId\)/);
  });

  it("账户 id 仍走有限数字（URL 参数不许 NaN 直传）", () => {
    expect(detailComposable).toMatch(/const ledgerIdNum = computed/);
    expect(detailComposable).toContain("Number.isFinite(n)");
    expect(overview).not.toMatch(/Number\(p\.ledgerId\)/);
  });

  it("类现金锚点随整块消失（不留死链）", () => {
    expect(cashLike).toMatch(/<template v-if="visible">/);
    expect(cashLike).toContain(':id="anchorId"');
    expect(overview).toContain('anchor-id="nav-cash-like"');
  });

  it("页内导航：锚点与标签一一对应，标签与区块标题逐字一致", () => {
    const anchors = collectAnchors();
    const labels = collectLabels();

    expect(
      anchors.length,
      "本页没有 nav-* 锚点，页内导航是空的"
    ).toBeGreaterThan(1);
    expect([...anchors].sort()).toEqual([...labels.keys()].sort());
    for (const [id, label] of labels) {
      expect(
        titleSources.some(src => src.includes(`title="${label}"`)),
        `标签「${label}」（${id}）在区块标题里找不到同名字样`
      ).toBe(true);
    }
  });
});
