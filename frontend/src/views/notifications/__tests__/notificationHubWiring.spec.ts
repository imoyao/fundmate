/**
 * 统一消息中心 shell 的接线与纯函数回归（docs/design/notifications-ia.md §13 / §14）。
 *
 * 用户 2026-12-19 拍板：三个页签「消息 / 提醒规则（原提醒中心）/ 通知设置（原消息设置）」
 * 共用统一页头，不新增侧边栏菜单；铃铛浮层底部只留「全部已读 N」+「查看全部 ›」。
 *
 * 用户 2026-12-22（源 CNB #1877）拍板：**三块并成一条路由 `/notifications`** ——
 * 三条路由各挂一次组件时，切页签 = 换路由 = 组件重挂载（布局层用 `route.fullPath`
 * 作 `<component :key>`），三页重新取数并闪一下，就是用户说的「点一下整页刷新」。
 * 旧三条地址保留为 redirect（书签 / 站内入口）。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import watch from "@/router/modules/watch";
import {
  NOTIFICATION_HUB_LEGACY_REDIRECTS,
  NOTIFICATION_HUB_TABS,
  buildHubTabOptions,
  hubPanelOfQuery,
  hubSubtitleOf
} from "@/components/NotificationHubShell/hubTabs";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

describe("统一消息中心 shell（单路由页签）", () => {
  it("单路由 /notifications 挂 hub 壳，三条旧地址保留为 redirect（书签不能 404）", () => {
    const home = read("router/modules/home.ts");
    expect(home).toMatch(/path:\s*["']\/notifications["']/);
    expect(home).toContain("@/views/notifications/hub.vue");

    // 旧地址仍在路由表里，且是 redirect 而不是 component
    expect(read("router/modules/watch.ts")).toMatch(
      /path:\s*["']\/asset\/alert-center["']/
    );
    expect(read("router/modules/remaining.ts")).toMatch(
      /path:\s*["']\/settings\/notifications["']/
    );
    expect(NOTIFICATION_HUB_LEGACY_REDIRECTS).toEqual({
      "/asset/alert-center": "alerts",
      "/settings/notifications": "settings"
    });
  });

  it("旧地址的 redirect 把 query 原样带走（丢 query = 静默退回别的面板）", () => {
    type RedirectFn = (to: { query: Record<string, string> }) => {
      path: string;
      query: Record<string, string>;
    };
    const legacy = (watch[0]?.children ?? []).find(
      c => c.path === "/asset/alert-center"
    );
    expect(typeof legacy?.redirect).toBe("function");
    const redirect = legacy?.redirect as unknown as RedirectFn;
    expect(redirect({ query: { focus: "12" } })).toEqual({
      path: "/notifications",
      query: { focus: "12", tab: "alerts" }
    });
    expect(redirect({ query: {} })).toEqual({
      path: "/notifications",
      query: { tab: "alerts" }
    });
  });

  it("三块面板都由 hub 壳渲染（面板自己不再挂 shell，否则同页三个页头）", () => {
    const hub = read("views/notifications/hub.vue");
    expect(hub).toContain("NotificationHubShell");
    expect(hub).toContain("./index.vue");
    expect(hub).toContain("@/views/asset/alert-center/index.vue");
    expect(hub).toContain("./settings/index.vue");

    for (const panel of [
      "views/notifications/index.vue",
      "views/asset/alert-center/index.vue",
      "views/notifications/settings/index.vue"
    ]) {
      const src = read(panel);
      // 面板只渲染内容：不自带 NotificationHubShell（会嵌套出第二个页头）
      expect(src).not.toContain(
        'from "@/components/NotificationHubShell/index.vue"'
      );
    }
  });

  it("页签是组件内状态：首次进入才挂载 + v-show 切换，不换路由（换路由=重挂载）", () => {
    const hub = read("views/notifications/hub.vue");
    // 三块面板都在同一页 DOM 里，用 v-show 切显示
    expect(hub).toContain("v-show=\"current === 'messages'\"");
    expect(hub).toContain("v-show=\"current === 'alerts'\"");
    expect(hub).toContain("v-show=\"current === 'settings'\"");
    // 首次进入才挂载（visited 门）——否则一进页就把三页的接口全打一遍
    expect(hub).toContain("visited.includes");
    // ⚠️ 不得把当前面板写回 URL（query 改写会让 fullPath 变化 ⇒ 组件重建）
    expect(hub).not.toMatch(/router\.(replace|push)\(/);
    expect(hub).toContain("provideHubPanelGuard");
  });

  it("?tab= 只作入站寻址：旧地址重定向后落到对应面板", () => {
    expect(hubPanelOfQuery("alerts")).toBe("alerts");
    expect(hubPanelOfQuery("settings")).toBe("settings");
    expect(hubPanelOfQuery("messages")).toBe("messages");
    expect(hubPanelOfQuery("nope")).toBe("messages");
    expect(hubPanelOfQuery(undefined)).toBe("messages");
  });

  it("页签用 SegmentedControl，页签三项固定；面板副标题随页签换", () => {
    const shell = read("components/NotificationHubShell/index.vue");
    expect(shell).toContain("SegmentedControl");
    expect(shell).toContain("PageHeaderBar");
    expect(shell).toContain("watchlist_alert_unread_count");

    const options = buildHubTabOptions(0);
    expect(options.map(o => o.label)).toEqual(["消息", "提醒规则", "通知设置"]);
    expect(options.map(o => o.value)).toEqual([
      "messages",
      "alerts",
      "settings"
    ]);
    expect(NOTIFICATION_HUB_TABS).toHaveLength(3);
    expect(hubSubtitleOf("settings")).toContain("站内提醒");
    expect(hubSubtitleOf("alerts")).toContain("越线");
  });

  it("提醒规则徽章只挂在提醒规则页签上：>0 显示数字，0 不占位", () => {
    const none = buildHubTabOptions(0);
    expect(none.every(o => o.count === undefined)).toBe(true);

    const three = buildHubTabOptions(3);
    expect(three.find(o => o.value === "alerts")?.count).toBe(3);
    expect(
      three.filter(o => o.value !== "alerts").every(o => o.count === undefined)
    ).toBe(true);
  });

  it("面板主操作挂进统一页头操作槽（Teleport），且只在激活时占位", () => {
    const shell = read("components/NotificationHubShell/index.vue");
    expect(shell).toContain("HUB_ACTION_SLOT_ID");

    const messages = read("views/notifications/index.vue");
    expect(messages).toContain("Teleport");
    expect(messages).toContain("hubActive");

    const alerts = read("views/asset/alert-center/index.vue");
    expect(alerts).toContain("Teleport");
    expect(alerts).toContain("hubActive");
    expect(alerts).toContain("添加预警");
  });

  it("三块面板共用一档内容列（此前 720 / 900 / 1400 三套，切页签页头跟着跳）", () => {
    const hub = read("views/notifications/hub.vue");
    // 单一来源：壳上写一次 --layout-content-width，面板不再自写 max-width
    expect(hub).toContain("max-width: var(--layout-content-width)");
    expect(read("views/notifications/index.vue")).not.toContain(
      "max-width: 720px"
    );
    expect(read("views/notifications/settings/index.vue")).not.toContain(
      "max-width: 900px"
    );
    const alertsStyle = read("views/asset/alert-center/index.vue");
    expect(alertsStyle).not.toContain("max-width: var(--layout-content-width)");
  });

  it("铃铛浮层底部只留「全部已读 N」（仅 N>0）+「查看全部 ›」", () => {
    const bell = read("layout/components/lay-notice/index.vue");
    expect(bell).toContain("全部已读 {{ readableCount }}");
    expect(bell).toContain("查看全部 ›");
    expect(bell).toContain('v-if="readableCount > 0"');
    expect(bell).not.toContain("提醒中心");
    expect(bell).not.toContain("消息设置");
    expect(bell).not.toContain("/asset/alert-center");
    expect(bell).not.toContain("/settings/notifications");
  });

  it("API 类型声明带上只读的自选提醒未读触发数", () => {
    const api = read("api/notification.ts");
    expect(api).toContain("watchlist_alert_unread_count");
  });
});
