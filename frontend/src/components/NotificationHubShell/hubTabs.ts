/**
 * 消息中心三个页签的纯数据定义（docs/design/notifications-ia.md §13）。
 *
 * 路由是旧地址（三个页面都能直接打开 / 书签访问），页签只负责互相跳转；
 * 「提醒规则」页签的数量徽章取后端只读统计 `watchlist_alert_unread_count`，
 * 0 时省略（SegmentedControl 传 0 会渲染数字，这里不传即不占位）。
 */
export type NotificationHubPath =
  "/notifications" | "/asset/alert-center" | "/settings/notifications";

export interface NotificationHubTab {
  label: string;
  value: NotificationHubPath;
}

export interface NotificationHubTabOption extends NotificationHubTab {
  count?: number;
}

export const NOTIFICATION_HUB_TABS: readonly NotificationHubTab[] = [
  { label: "消息", value: "/notifications" },
  { label: "提醒规则", value: "/asset/alert-center" },
  { label: "通知设置", value: "/settings/notifications" }
];

export function buildHubTabOptions(
  watchlistAlertUnread: number
): NotificationHubTabOption[] {
  return NOTIFICATION_HUB_TABS.map(tab => ({
    label: tab.label,
    value: tab.value,
    count:
      tab.value === "/asset/alert-center" && watchlistAlertUnread > 0
        ? watchlistAlertUnread
        : undefined
  }));
}
