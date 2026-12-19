/**
 * 提醒中心的**接线**回归（源 CNB #1684）。
 *
 * 这份功能最可能的失败形态是「写了但没接上」（同 CNB #564 与
 * `notificationPushWiring.spec.ts` 的立场）：页面在仓库、单测全绿、用户到不了。
 * 故用源码断言钉住四处接线：
 *
 * 1. 路由已登记（hidden 路由，且 `showLink: false` 不进侧边栏——`routeRankGuard` 钉死侧栏）；
 * 2. 自选页图标区有入口指向它（否则用户「没有看到入口」）；
 * 3. 抽屉提醒区块也指向它（「统一入口」从哪都能进）；
 * 4. 一览接口用的是 `GET /api/watchlist/alerts/overview/`（**只读**，
 *    不是那个会顺带扫描写库的 `/alerts/`）。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

describe("提醒中心：接线", () => {
  it("路由已登记，且是 hidden 路由（不新增侧边栏菜单）", () => {
    const routes = read("router/modules/watch.ts");
    expect(routes).toMatch(/path:\s*["']\/asset\/alert-center["']/);
    expect(routes).toContain("@/views/asset/alert-center/index.vue");
    expect(routes).toMatch(/showLink:\s*false/);
  });

  it("自选页图标区有入口（用户找不到入口就是没做）", () => {
    const head = read(
      "views/asset/watchlist/components/WatchlistHeadPrimary.vue"
    );
    // 组件是纯展示 + 事件转发：按钮 emit，URL 只出现在页面（可测的一处跳转）
    expect(head).toContain("open-alert-center");
    expect(head).toContain("emit('open-alert-center')");
    const page = read("views/asset/watchlist/index.vue");
    expect(page).toContain("/asset/alert-center");
  });

  it("抽屉的提醒区块也有入口（统一入口从哪都能进）", () => {
    const section = read(
      "views/asset/watchlist/components/quickView/QuickViewAlertSection.vue"
    );
    expect(section).toContain("/asset/alert-center");
  });

  it("一览走只读 overview 端点（不调会顺带扫描写库的 /alerts/）", () => {
    const api = read("api/watchlistAlerts.ts");
    expect(api).toContain('"/api/watchlist/alerts/overview/"');
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("getAlertOverview");
    expect(comp).not.toContain('"/api/watchlist/alerts/"');
  });

  it("页面渲染「距现价多远」提示（用户点名的体验细节）", () => {
    const card = read("views/asset/alert-center/components/AlertItemCard.vue");
    expect(card).toContain("distanceOf");
    const editor = read(
      "views/asset/alert-center/components/AlertRuleEditor.vue"
    );
    expect(editor).toContain("distanceOf");
  });
});
