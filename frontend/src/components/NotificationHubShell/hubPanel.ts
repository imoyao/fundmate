/**
 * 当前激活面板的注入上下文（源 CNB #1877 单路由页签）。
 *
 * 面板的主操作通过 `<Teleport :to="'#' + HUB_ACTION_SLOT_ID" defer>` 挂进统一页头。
 * Teleport 的内容**不继承**面板根节点上的 `v-show`，故必须由面板自己判断
 * 「我现在是不是激活的那一页」——否则三个面板的按钮会同时挤在页头里。
 */
import { computed, inject, provide, type ComputedRef, type Ref } from "vue";
import type { NotificationHubPanelKey } from "./hubTabs";

const HUB_PANEL_KEY = Symbol("notification-hub-panel");

/** 壳侧：把「当前面板」下发（壳只此一处 provide） */
export function provideHubPanel(panel: Ref<NotificationHubPanelKey>): void {
  provide(HUB_PANEL_KEY, panel);
}

/** 面板侧：本面板是否当前激活（未被壳包裹时恒真，便于单独挂载 / 单测） */
export function useHubPanelActive(
  key: NotificationHubPanelKey
): ComputedRef<boolean> {
  const panel = inject<Ref<NotificationHubPanelKey> | null>(
    HUB_PANEL_KEY,
    null
  );
  if (!panel) return computed(() => true);
  return computed(() => panel.value === key);
}
