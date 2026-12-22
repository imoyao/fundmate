/**
 * 面板切换守卫的登记处（源 CNB #1877 单路由页签）。
 *
 * 三块并成**单路由**后，切页签不再触发 `onBeforeRouteLeave` —— 面板里那条
 * 「默认设置改了没保存要问一句」（#1880）在切页签这条路上会整条失效。
 * 故由壳统一问一句：面板调 `useHubPanelGuard` 登记判据，壳取 `provideHubPanelGuard`
 * 的返回值在切换前调用（返回 false = 留在本页，**不切换**）。
 */
import { inject, provide, type Ref } from "vue";

export type HubPanelGuard = () => Promise<boolean>;

const KEY = Symbol("notification-hub-panel-guard");

/** 壳侧：登记处（只此一处 provide） */
export function provideHubPanelGuard(): Ref<HubPanelGuard | null> {
  const slot = { value: null } as Ref<HubPanelGuard | null>;
  provide(KEY, slot);
  return slot;
}

/** 面板侧：登记「切走本面板前要问一句」的判据 */
export function useHubPanelGuard(guard: HubPanelGuard): void {
  const slot = inject<Ref<HubPanelGuard | null> | null>(KEY, null);
  if (slot) slot.value = guard;
}
