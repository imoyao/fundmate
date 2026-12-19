<!--
  提醒中心 · 最近触发记录（2026-12-19）：取本家庭 watchlist_alert 来源的站内通知，
  倒序展示上次触发时间与内容；只读，刷新由页面触发。
-->
<script setup lang="ts">
import { computed } from "vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import type { WatchlistAlertHistoryItem } from "@/api/watchlistAlerts";
import { formatTriggeredAt } from "../alertCenterModel";

defineOptions({ name: "AlertHistoryCard" });

const props = defineProps<{
  items: WatchlistAlertHistoryItem[];
  loading?: boolean;
  failed?: boolean;
}>();

const emit = defineEmits<{
  (e: "refresh"): void;
}>();

const rows = computed(() =>
  props.items.map(item => ({
    ...item,
    timeText: formatTriggeredAt(item.created_at)
  }))
);
</script>

<template>
  <section class="ahc-card">
    <SectionHeader title="最近触发记录">
      <template #action>
        <el-button :loading="loading" @click="emit('refresh')">
          <IconifyIconOffline icon="ep:refresh" class="mr-1" />
          刷新
        </el-button>
      </template>
    </SectionHeader>

    <p v-if="failed" class="ahc-hint">触发记录暂时取不到，请稍后重试。</p>
    <p v-else-if="loading && !rows.length" class="ahc-hint">加载中…</p>
    <p v-else-if="!rows.length" class="ahc-hint">
      还没有触发记录。提醒越线后会在这里留下最近 20 条。
    </p>
    <ul v-else class="ahc-list">
      <li v-for="item in rows" :key="item.id" class="ahc-item">
        <div class="ahc-item__head">
          <span class="ahc-item__title">{{ item.title }}</span>
          <span class="ahc-item__time">{{ item.timeText }}</span>
        </div>
        <p v-if="item.body" class="ahc-item__body">{{ item.body }}</p>
      </li>
    </ul>
  </section>
</template>

<style scoped lang="scss">
.ahc-card {
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-raised);
}

.ahc-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.ahc-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.ahc-item {
  padding: var(--space-2) var(--space-compact);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.ahc-item__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.ahc-item__title {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.ahc-item__time {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.ahc-item__body {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}
</style>
