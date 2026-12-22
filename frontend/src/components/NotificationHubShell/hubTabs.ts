/**
 * 消息中心三个面板的纯数据定义（docs/design/notifications-ia.md §13 / §14）。
 *
 * 2026-12-22（源 CNB #1877）：三页合并到**单路由** `/notifications`，页签用组件内状态
 * 切面板（首次进入才挂载 + `v-show`），不再 `router.push` 换路由 —— 布局层
 * `lay-content` 用 `route.fullPath` 作 `<component :key>`，换路由就会整页重建、
 * 三页各自重新取数并闪一下（用户原话「点一下整页刷新」）。
 *
 * `?tab=` **只作入站寻址**（旧路由重定向 / 分享链接），页内切页签刻意不写回 URL：
 * 任何 query 改写都会让 `fullPath` 变化、组件重建（同 `views/asset/inventory/index.vue`
 * 的结论）。三条旧路由保留为 redirect，旧书签与站内入口照旧可用。
 */
export type NotificationHubPanelKey = "messages" | "alerts" | "settings";

export interface NotificationHubTab {
  label: string;
  value: NotificationHubPanelKey;
  /** 面板副标题：切页签时页头第二行跟着换（原来由各页自绘 shell 时各说各的） */
  subtitle: string;
}

export interface NotificationHubTabOption extends NotificationHubTab {
  count?: number;
}

export const NOTIFICATION_HUB_TABS: readonly NotificationHubTab[] = [
  {
    label: "消息",
    value: "messages",
    subtitle: "待办、提醒与归档都在这里；点一条直接去它的现场。"
  },
  {
    label: "提醒规则",
    value: "alerts",
    subtitle:
      "一处设好阈值，到价 / 单日涨跌 / 回撤 / 持有收益率越线时进消息盒提醒你"
  },
  {
    label: "通知设置",
    value: "settings",
    subtitle: "站内提醒的开关与范围。"
  }
];

/** 页头操作槽的 DOM id：面板用 `<Teleport>` 把主操作挂进统一页头（只有激活的那页挂） */
export const HUB_ACTION_SLOT_ID = "notification-hub-action";

/** 旧路由 → 面板（保留为 redirect：书签 / 外链 / 站内入口的不变量） */
export const NOTIFICATION_HUB_LEGACY_REDIRECTS: Record<
  string,
  NotificationHubPanelKey
> = {
  "/asset/alert-center": "alerts",
  "/settings/notifications": "settings"
};

/** `?tab=` 入站寻址：只认面板枚举，认不出就落回「消息」 */
export function hubPanelOfQuery(tab: unknown): NotificationHubPanelKey {
  if (typeof tab === "string") {
    const hit = NOTIFICATION_HUB_TABS.find(t => t.value === tab);
    if (hit) return hit.value;
  }
  return "messages";
}

/** 面板副标题（未知值落回「消息」那句） */
export function hubSubtitleOf(panel: NotificationHubPanelKey): string {
  return (
    NOTIFICATION_HUB_TABS.find(t => t.value === panel)?.subtitle ??
    NOTIFICATION_HUB_TABS[0].subtitle
  );
}

export function buildHubTabOptions(
  watchlistAlertUnread: number
): NotificationHubTabOption[] {
  return NOTIFICATION_HUB_TABS.map(tab => ({
    label: tab.label,
    value: tab.value,
    count:
      tab.value === "alerts" && watchlistAlertUnread > 0
        ? watchlistAlertUnread
        : undefined,
    subtitle: tab.subtitle
  }));
}
