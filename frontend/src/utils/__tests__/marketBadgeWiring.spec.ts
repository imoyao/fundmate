/**
 * 市场徽标的**接线**回归（源 CNB #1684 四轮）。
 *
 * 判据（`marketBadgeOf`）本身在 `marketBadge.spec.ts` 里钉住了。这份文件钉的是
 * 两件「写了但没接上 / 收口之后又长回第二份」的失败形态：
 *
 * 1. **混排表真的接了 `badge`** —— 自选、流水、持仓、清仓周期、探市观察列表…
 *    加判据却不传 prop 的话，页面看起来什么都没变（同 CNB #564「写好了不等于会跑」）；
 * 2. **单一品类的表刻意不接** —— 徽标是消歧工具，单一市场里只是噪声（判据见
 *    `docs/design/components.md`「市场徽标（badge）」小节）；
 * 3. **全站只有一份徽标实现** —— 上一轮就撞过：提醒中心自己写了一份（还漂出了
 *    板块级与「可转债」两处不一致），必须转调 `@/utils/marketBadge`。
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

/** 混排表（跨市场，badge 判据成立）：docs/design/components.md 里逐行登记 */
const MIXED = [
  "views/asset/watchlist/columnRenderers.tsx",
  "components/WatchlistWidget/WatchlistWidgetTable.vue",
  "components/TransactionTable/TransactionAssetCell.vue",
  "views/asset/ledgers/components/LedgerDetailHoldingsPane.vue",
  "views/asset/inventory/components/InvestmentPositionTable.vue",
  "views/asset/cleared-cycles/ClearedCyclesTable.vue",
  "views/asset/cleared-cycles/ClearedCycleCards.vue",
  "views/asset/cleared-cycles/ClearedCycleMonth.vue",
  "views/asset/panorama/components/DetailGroupList.vue",
  "views/asset/portfolio/portfolioDetail/PortfolioHoldingsCard.vue",
  "views/asset/portfolio/portfolioDetail/PortfolioUnarchivedCard.vue",
  "views/asset/dividends/components/DividendHoldingTable.vue",
  "views/asset/investment/mcp-import/components/FlowPreviewTable.vue",
  "views/explore/components/ExploreWatchlistTable.vue",
  "views/explore/components/ExploreWatchlistCards.vue"
];

/** 单一品类 / 单一市场的表：刻意不加（加了就是噪声） */
const SINGLE_MARKET = [
  "views/asset/fund-checkup/components/CheckupTable.vue",
  "components/EaccountReconcilePanel/ReconcileTable.vue",
  "views/product/components/mgrSection/ManagerFundList.vue",
  "views/product/components/advisorSection/AdvisorHoldingsTable.vue",
  "views/asset/inventory/components/CategoryAssetTable.vue",
  "views/asset/inventory/components/OtherInvestmentTable.vue"
];

describe("徽标接线：混排表真的传了 badge", () => {
  it.each(MIXED)("%s 引了唯一实现并传了 :badge", rel => {
    const s = read(rel);
    expect(s).toContain('from "@/utils/marketBadge"');
    expect(s).toMatch(/:badge=|badge:\s*marketBadgeOf/);
  });
});

describe("徽标接线：单一品类/单市场的表刻意不传（判据见 components.md）", () => {
  it.each(SINGLE_MARKET)("%s 没有 badge", rel => {
    expect(read(rel)).not.toContain("marketBadgeOf");
  });
});

describe("徽标实现只此一份", () => {
  it("全仓只有 utils/marketBadge.ts 定义 marketBadgeOf 函数体", () => {
    const hits: string[] = [];
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        const full = join(dir, name);
        if (statSync(full).isDirectory()) {
          walk(full);
          continue;
        }
        if (!/\.(ts|tsx|vue)$/.test(name) || /__tests__/.test(full)) continue;
        if (/export function marketBadgeOf/.test(readFileSync(full, "utf-8"))) {
          hits.push(relative(SRC, full).replace(/\\/g, "/"));
        }
      }
    };
    walk(SRC);
    expect(hits).toEqual(["utils/marketBadge.ts"]);
  }, 15000);

  it("提醒中心（alertCenterModel）转调同一实现，不再有第二份推断", () => {
    const s = read("views/asset/alert-center/alertCenterModel.ts");
    expect(s).toContain('from "@/utils/marketBadge"');
    // 上一轮那份按代码段推板块级的写法已删除（注释里提到不算，只看返回值）
    expect(s).not.toContain('startsWith("SH688")');
    expect(s).not.toContain('return "创业板"');
    expect(s).not.toContain('return "科创"');
    expect(s).not.toContain('return "沪A"');
  });
});
