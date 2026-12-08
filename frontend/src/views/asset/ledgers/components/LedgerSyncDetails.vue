<!--
  LedgerSyncDetails · 数据同步对照条的「详情」折叠区（2026-12-07）

  从 `LedgerSyncStrip` 拆出：这些内容是**第一次要看、之后很少看**的说明性信息
  （上游六项数字、能力矩阵、留痕口径），不该每次进页面都占半屏，也不该和
  「上游 ⇄ 本地」那条对照行挤在同一个文件里（那个文件归页面规模门禁管，
  阈值 400 行、只减不增）。

  `planned` 能力显式标「待接入」而不是画一个点了没反应的按钮（D140 ④）。
-->
<template>
  <div class="sync-details">
    <div v-if="metrics.length" class="sync-details__metrics">
      <div
        v-for="metric in metrics"
        :key="metric.key"
        class="sync-details__metric"
        :data-metric="metric.key"
      >
        <span class="sync-details__label">{{ metric.label }}</span>
        <MoneyDisplay
          :value="metric.value"
          size="sm"
          :show-sign="metric.signed === true"
        />
      </div>
    </div>
    <p v-else class="sync-details__note">
      还没有同步记录，没有可对照的上游数字。
    </p>

    <p v-if="changeText" class="sync-details__note">{{ changeText }}</p>

    <div class="sync-details__caps">
      <span class="sync-details__label">可同步数据</span>
      <span
        v-for="cap in caps.ready"
        :key="cap.key"
        class="sync-details__cap"
        :title="cap.detail"
      >
        <IconifyIconOffline icon="ep:circle-check-filled" />
        {{ cap.label }}
      </span>
      <span
        v-for="cap in caps.planned"
        :key="cap.key"
        class="sync-details__cap is-planned"
        :title="`${cap.detail}（待接入）`"
      >
        {{ cap.label }} · 待接入
      </span>
    </div>

    <p class="sync-details__foot">
      同步只读取上游数据，不会改写本账本的流水与持仓；上游报的总资产随每次同步
      留痕，用来解释「上游总资产」与「本地持仓市值」之间的差。
    </p>
  </div>
</template>

<script setup lang="ts">
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import type { SyncMetric } from "../ledgerSyncModel";

defineOptions({ name: "LedgerSyncDetails" });

defineProps<{
  metrics: SyncMetric[];
  caps: {
    ready: { key: string; label: string; detail: string }[];
    planned: { key: string; label: string; detail: string }[];
  };
  changeText: string;
}>();
</script>

<style scoped>
.sync-details {
  padding-top: var(--space-3);
  margin-top: var(--space-3);
  border-top: 1px dashed var(--border-light);
}

.sync-details__metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(132px, 1fr));
  gap: var(--space-3);
}

.sync-details__metric {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.sync-details__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-details__note,
.sync-details__foot {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-details__note {
  color: var(--text-secondary);
}

.sync-details__caps {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-3);
}

.sync-details__cap {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: 2px 8px;
  font-size: var(--text-label);
  color: var(--color-success-ink);
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.sync-details__cap.is-planned {
  color: var(--text-tertiary-ink);
}
</style>
