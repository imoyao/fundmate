<!--
  消息中心统一 shell（docs/design/notifications-ia.md §13 → §14 单路由页签）。

  「消息 / 提醒规则 / 通知设置」三块**共用一条路由** `/notifications`，页签用组件内
  状态切面板（首次进入才挂载 + `v-show`），**不再 `router.push` 换路由**：
  布局层 `lay-content` 用 `route.fullPath` 作 `<component :key>`，换路由就整页重建、
  三页各自重新取数并闪一下 —— 那正是用户说的「点一下整页刷新」。
  三条旧路由保留为 redirect（带 `?tab=` 入站寻址），书签与站内入口照旧可用。

  页签用 `SegmentedControl`（全站唯一分段控制器实现），不在页面手写 tablist 角色。
  各面板的主操作（「全部已读」/「添加预警」）通过 `HUB_ACTION_SLOT_ID` 的 Teleport 目标
  挂进页头操作槽 —— 只有激活的那一页才占位，页头因此不随页签跳动。
-->
<script setup lang="ts">
import { computed, onActivated, onMounted, ref, watch } from "vue";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { getUnreadCount } from "@/api/notification";
import {
  HUB_ACTION_SLOT_ID,
  buildHubTabOptions,
  hubSubtitleOf,
  type NotificationHubPanelKey
} from "./hubTabs";

defineOptions({ name: "NotificationHubShell" });

const panel = defineModel<NotificationHubPanelKey>("panel", {
  required: true
});

const props = withDefaults(
  defineProps<{
    /** 页头主标题：三页统一为「消息中心」，避免同一壳里换标题造成割裂 */
    title?: string;
  }>(),
  { title: "消息中心" }
);

/** 自选提醒未读触发数（只读，来自 unread-count 端点，与消息未读同源） */
const alertUnread = ref(0);

/** 数量徽章只挂在「提醒规则」上，且 0 不显示（没有触发时不该占位） */
const tabOptions = computed(() => buildHubTabOptions(alertUnread.value));

/** 副标题随当前面板切换（原来由各页自绘 shell 时各写一句） */
const subtitle = computed(() => hubSubtitleOf(panel.value));

function onTabChange(value: string): void {
  if (value === panel.value) return;
  panel.value = value as NotificationHubPanelKey;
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
watch(panel, () => void loadAlertUnread());
</script>

<template>
  <PageHeaderBar :title="props.title" :subtitle="subtitle">
    <template #action>
      <div class="notify-hub__actions">
        <SegmentedControl
          :model-value="panel"
          :options="tabOptions"
          aria-label="消息中心分区"
          @update:model-value="onTabChange"
        />
        <!-- 面板主操作的落点（`<Teleport :to="'#' + HUB_ACTION_SLOT_ID">`）：
             只有激活的那一页会挂内容，页头操作槽因此只剩一处，不随页签跳动。 -->
        <div :id="HUB_ACTION_SLOT_ID" class="notify-hub__slot" />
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

.notify-hub__slot {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
}
</style>
