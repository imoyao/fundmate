<!--
  消息中心统一 shell（docs/design/notifications-ia.md §13）。

  三个页签把原来分散的入口收在一处：消息（/notifications）/ 提醒规则
  （/asset/alert-center，原提醒中心）/ 通知设置（/settings/notifications，原消息设置）。
  路由本身保留不变，三个页面各自仍可直达；本组件只提供统一页头与页签导航，
  不承载各页业务内容。页签用 `SegmentedControl`（全站唯一分段控制器实现），
  不在页面手写 tablist 角色。
-->
<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { getUnreadCount } from "@/api/notification";
import {
  NOTIFICATION_HUB_TABS,
  buildHubTabOptions,
  type NotificationHubPath
} from "./hubTabs";

defineOptions({ name: "NotificationHubShell" });

withDefaults(
  defineProps<{
    /** 页头主标题：三页统一为「消息中心」，避免同一壳里换标题造成割裂 */
    title?: string;
    /** 副标题：说明当前页签这一块做什么 */
    subtitle?: string;
  }>(),
  { title: "消息中心", subtitle: "" }
);

const route = useRoute();
const router = useRouter();

/** 自选提醒未读触发数（只读，来自 unread-count 端点，与消息未读同源） */
const alertUnread = ref(0);

const activeTab = computed<NotificationHubPath>(() => {
  const hit = NOTIFICATION_HUB_TABS.find(tab => tab.value === route.path);
  return hit?.value ?? "/notifications";
});

/** 数量徽章只挂在「提醒规则」上，且 0 不显示（没有触发时不该占位） */
const tabOptions = computed(() => buildHubTabOptions(alertUnread.value));

function onTabChange(value: string): void {
  if (value === route.path) return;
  const hit = NOTIFICATION_HUB_TABS.find(tab => tab.value === value);
  if (hit) void router.push(hit.value);
}

async function loadAlertUnread(): Promise<void> {
  try {
    const res = await getUnreadCount();
    alertUnread.value = res.data?.watchlist_alert_unread_count ?? 0;
  } catch (e) {
    // 徽章是增强信息：拉取失败不打断页面，也不把上一次的数字清零
    console.debug("[notification-hub] 提醒规则未读数拉取失败，沿用上次值", e);
  }
}

onMounted(loadAlertUnread);
onActivated(loadAlertUnread);
watch(
  () => route.path,
  () => void loadAlertUnread()
);
</script>

<template>
  <PageHeaderBar :title="title" :subtitle="subtitle">
    <template #action>
      <div class="notify-hub__actions">
        <SegmentedControl
          :model-value="activeTab"
          :options="tabOptions"
          aria-label="消息中心分区"
          @update:model-value="onTabChange"
        />
        <slot name="action" />
      </div>
    </template>
  </PageHeaderBar>
  <slot />
</template>

<style scoped lang="scss">
.notify-hub__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  max-width: 100%;
}
</style>
