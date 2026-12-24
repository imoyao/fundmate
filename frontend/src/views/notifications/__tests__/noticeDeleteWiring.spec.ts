/**
 * 消息中心删除与规则同步接线回归（2026-12-19）。
 *
 * 用户拍板口径：
 * 1. 行内展开确认条，不弹窗；
 * 2. 删消息不默认删规则：勾选框默认未勾，勾了才调 stop-rule，且必须显眼展示；
 * 3. 持仓标的勾选关闭规则时给出「你还持有该产品」提示与「保留提醒」；
 * 4. 待办不可删；归档可「清空归档」，且只清已读 / 过期提醒。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { NotificationItem } from "@/api/notification";
import { toListItem } from "@/utils/notificationDisplay";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

function make(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id: 1,
    level: "P1",
    category: "watchlist",
    title: "到价提醒",
    body: "现价触及你设的线。",
    source_type: "watchlist_alert",
    source_key: "SH600519",
    is_read: false,
    created_at: "2026-12-19T10:00:00",
    read_at: null,
    kind: "fyi",
    action_label: "去自选",
    action_path: "/watchlist",
    collapse_count: 1,
    expired: false,
    context: {
      in_watchlist: true,
      watchlist_item_id: 1,
      watchlist_status: "HOLDING",
      is_held: true,
      rule: {
        alert_type: "PRICE_UP",
        label: "到价提醒（涨到 1500 元）",
        scope: "item",
        rule_id: 7,
        is_active: true,
        can_stop: true,
        already_off: false,
        stop_label: "同时删除这条到价提醒规则，不再提醒"
      }
    },
    ...overrides
  };
}

describe("toListItem 透传 watchlist_alert 上下文", () => {
  it("普通消息 context 为空对象时归一成 null", () => {
    const item = toListItem(make({ context: undefined }));
    expect(item.context).toBeNull();
  });

  it("自选提醒保留规则 / 持仓信息供确认条使用", () => {
    const item = toListItem(make());
    expect(item.context?.is_held).toBe(true);
    expect(item.context?.rule.label).toContain("到价提醒");
    expect(item.context?.rule.can_stop).toBe(true);
  });
});

describe("API 端点声明", () => {
  const api = read("api/notification.ts");

  it("有删除消息、关闭规则、清空归档三个方法", () => {
    expect(api).toContain("deleteNotification");
    expect(api).toContain("stopNotificationRule");
    expect(api).toContain("clearNotificationsArchive");
    expect(api).toContain("/stop-rule/");
    expect(api).toContain("clear-archive/");
    expect(api).toMatch(/"delete",\s*`\$\{BASE_URL\}\$\{id\}\/`/);
  });
});

describe("删除确认条与规则同步", () => {
  const confirm = read(
    "views/notifications/components/NoticeDeleteConfirm.vue"
  );
  const center = read(
    "views/notifications/composables/useNotificationCenter.ts"
  );
  const page = read("views/notifications/index.vue");

  it("确认条不弹窗、勾选框默认不勾且文案随勾选变化", () => {
    expect(confirm).toContain("el-checkbox");
    expect(confirm).toContain("rule.stop_label");
    expect(confirm).toContain("删除消息");
    expect(confirm).toContain("删除并关闭提醒");
    expect(confirm).toContain("仍要关闭并删除");
    expect(confirm).toContain("该提醒规则已关闭");
  });

  it("持仓提示与「保留提醒」", () => {
    expect(confirm).toContain("你还持有该产品，建议继续关注");
    expect(confirm).toContain("保留提醒");
    expect(confirm).toContain("is_held");
  });

  it("删消息不默认关规则：只有勾选后才先调 stop-rule 再删除", () => {
    expect(center).toContain(
      "const shouldStop = deleteRuleChecked.value && ruleCanStop(item)"
    );
    expect(center).toMatch(
      /stopNotificationRule\(item\.id\)[\s\S]*deleteNotification\(item\.id\)/
    );
    expect(center).toContain("deleteRuleChecked.value = false");
  });

  it("待办不渲染删除入口；确认条挂在行内", () => {
    expect(page).toContain("NoticeDeleteConfirm");
    expect(page).toMatch(
      /v-if="item\.kind === 'fyi'"[\s\S]*startDelete\(item\)/
    );
    expect(page).toContain('v-model:checked="deleteRuleChecked"');
  });

  it("归档段提供清空归档入口", () => {
    expect(page).toContain("NoticeArchiveBar");
    expect(page).toContain("onClearArchive");
    expect(center).toContain("clearNotificationsArchive");
    expect(center).toContain("待办与未读提醒不会被动");
  });
});
