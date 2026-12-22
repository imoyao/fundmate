<!--
  消息中心 · `/notifications`（docs/design/notifications-ia.md §13 → §14 单路由页签）

  2026-12-22（源 CNB #1877）：把「消息 / 提醒规则 / 通知设置」三块从**三条路由**收成
  一条路由 + 组件内页签。原因不是好看——是「点一下整页刷新」：
  布局层 `layout/components/lay-content/index.vue` 用 `route.fullPath` 作
  `<component :key>`，换路由就重挂载组件，三页各自的 `load()` / `getUnreadCount()`
  全部重跑一遍，壳没变但页面会闪一下。

  做法：面板首次进入才挂载、之后 `v-show` 切换（**不写回 URL**，query 改写同样会让
  `fullPath` 变化 ⇒ 组件重建，同 `views/asset/inventory/index.vue` 的结论）；
  `?tab=` 只作入站寻址（旧路由 redirect / 分享链接）。三条旧路由保留为 redirect。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import NotificationHubShell from "@/components/NotificationHubShell/index.vue";
import {
  hubPanelOfQuery,
  type NotificationHubPanelKey
} from "@/components/NotificationHubShell/hubTabs";
import { provideHubPanel } from "@/components/NotificationHubShell/hubPanel";
import { provideHubPanelGuard } from "@/components/NotificationHubShell/hubLeaveGuard";
import NotificationMessagesPanel from "./index.vue";
import AlertCenterPanel from "@/views/asset/alert-center/index.vue";
import NotificationSettingsPanel from "./settings/index.vue";

defineOptions({ name: "Notifications" });

const route = useRoute();

/** 当前面板（`?tab=` 只作入站初值，页内切换不写回 URL） */
const current = ref<NotificationHubPanelKey>(hubPanelOfQuery(route.query.tab));

/** 已进入过的面板：首次进入才挂载，切走再回来是同一个实例（不重取数、不丢滚动） */
const visited = ref<NotificationHubPanelKey[]>([current.value]);

/** 面板主操作的落点判断（Teleport 内容不继承外层 `v-show`，须面板自判激活态） */
provideHubPanel(current);

/** 切换面板前要问一句的判据由面板自己登记（提醒规则页的「默认设置未保存」） */
const leaveGuard = provideHubPanelGuard();

/**
 * 页签切换走这里而不是直接 `v-model`：切走前先问登记了守卫的面板
 * （用户点「留在这里」时**不切换**，不是切了再问）。
 */
const panel = computed<NotificationHubPanelKey>({
  get: () => current.value,
  set: next => {
    if (next === current.value) return;
    const guard = leaveGuard.value;
    if (!guard) {
      applyPanel(next);
      return;
    }
    void guard().then(ok => {
      if (ok) applyPanel(next);
    });
  }
});

function applyPanel(next: NotificationHubPanelKey): void {
  current.value = next;
  if (!visited.value.includes(next)) visited.value.push(next);
}

/** `?tab=` 入站寻址（旧路由 redirect 带着它过来；同页再点也只换面板，不写回 URL） */
watch(
  () => route.query.tab,
  tab => (panel.value = hubPanelOfQuery(tab))
);
</script>

<template>
  <div class="notify-hub">
    <NotificationHubShell v-model:panel="panel">
      <div class="notify-hub__body">
        <NotificationMessagesPanel
          v-if="visited.includes('messages')"
          v-show="current === 'messages'"
        />
        <AlertCenterPanel
          v-if="visited.includes('alerts')"
          v-show="current === 'alerts'"
        />
        <NotificationSettingsPanel
          v-if="visited.includes('settings')"
          v-show="current === 'settings'"
        />
      </div>
    </NotificationHubShell>
  </div>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

/* 三块面板共用一档内容列：与 PageHeaderBar 同宽同内边距（--layout-content-width +
   --space-standard），页头与内容左边缘严格对齐（design.md「容器宽度单一来源」）。
   此前三页各写一档（720 / 900 / 1400），点页签时页头左右边缘跟着跳。 */
.notify-hub__body {
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard) var(--space-12);
  margin: 0 auto;

  @include bp.below("md") {
    padding: 0 var(--space-compact) var(--space-12);
  }
}
</style>
