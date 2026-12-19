/**
 * 统一消息中心 shell 的接线与纯函数回归（docs/design/notifications-ia.md §13）。
 *
 * 用户 2026-12-19 拍板：
 * 1. 三个页签「消息 / 提醒规则（原提醒中心）/ 通知设置（原消息设置）」共用统一页头，
 *    旧路由保留为直接可达地址，不新增侧边栏菜单；
 * 2. 铃铛浮层底部不再放「提醒中心 / 消息设置」，只留「全部已读 N」（N>0 才出现）+「查看全部 ›」；
 * 3. 「提醒规则」页签带只读的自选提醒未读触发数徽章（0 不显示）。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  NOTIFICATION_HUB_TABS,
  buildHubTabOptions
} from "@/components/NotificationHubShell/hubTabs";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

describe("统一消息中心 shell", () => {
  it("三个旧路由都保留，且三页都接入同一个 NotificationHubShell", () => {
    expect(read("router/modules/home.ts")).toMatch(
      /path:\s*["']\/notifications["']/
    );
    expect(read("router/modules/watch.ts")).toMatch(
      /path:\s*["']\/asset\/alert-center["']/
    );
    expect(read("router/modules/remaining.ts")).toMatch(
      /path:\s*["']\/settings\/notifications["']/
    );

    expect(read("views/notifications/index.vue")).toContain(
      "NotificationHubShell"
    );
    expect(read("views/asset/alert-center/index.vue")).toContain(
      "NotificationHubShell"
    );
    expect(read("views/notifications/settings/index.vue")).toContain(
      "NotificationHubShell"
    );
  });

  it("页签用 SegmentedControl，页签名与旧路由一一对应", () => {
    const shell = read("components/NotificationHubShell/index.vue");
    expect(shell).toContain("SegmentedControl");
    expect(shell).toContain("PageHeaderBar");
    expect(shell).toContain("watchlist_alert_unread_count");

    const options = buildHubTabOptions(0);
    expect(options.map(o => o.label)).toEqual(["消息", "提醒规则", "通知设置"]);
    expect(options.map(o => o.value)).toEqual([
      "/notifications",
      "/asset/alert-center",
      "/settings/notifications"
    ]);
    expect(NOTIFICATION_HUB_TABS).toHaveLength(3);
  });

  it("提醒规则徽章只挂在提醒规则页签上：>0 显示数字，0 不占位", () => {
    const none = buildHubTabOptions(0);
    expect(none.every(o => o.count === undefined)).toBe(true);

    const three = buildHubTabOptions(3);
    expect(three.find(o => o.value === "/asset/alert-center")?.count).toBe(3);
    expect(
      three
        .filter(o => o.value !== "/asset/alert-center")
        .every(o => o.count === undefined)
    ).toBe(true);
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
