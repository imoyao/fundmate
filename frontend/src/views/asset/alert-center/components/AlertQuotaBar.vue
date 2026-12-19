<!--
  提醒额度条（源 CNB #1684 三轮：ui-ux 系统性意见第 4 条）。

  「9/10」与「10/10」在纯文字里读起来是同一句灰字——用户看不出「快满了」。
  这里把额度做成**进度条 + 分层文案**（判定全在纯函数 `quotaView`，本组件只渲染）：

  - `ok`：进度条品牌色；
  - `near`：进度条转警示色 + 「再设 N 条将达上限」；
  - `full`：进度条满格 + 常驻「已达免费上限，开通后不限」——
    **满额不只把按钮灰掉**（ui-ux「别用 disabled 隐藏缺什么」），原因必须看得见；
  - `unlimited`（付费家庭）：不画进度条，只一行「已设 N 条 · 不限条数」——
    没有分母的进度条会让人误以为有上限。
-->
<script setup lang="ts">
import { computed } from "vue";
import type { WatchlistAlertQuota } from "@/api/watchlistAlerts";
import { quotaView, type AlertQuotaView } from "../alertCenterModel";

defineOptions({ name: "AlertQuotaBar" });

const props = defineProps<{
  quota: WatchlistAlertQuota | null;
}>();

const view = computed<AlertQuotaView>(() => quotaView(props.quota));
</script>

<template>
  <div v-if="view.level !== 'unknown'" class="aqb" :class="`is-${view.level}`">
    <div v-if="view.limit != null" class="aqb__row">
      <span class="aqb__label">免费额度</span>
      <span
        class="aqb__track"
        role="progressbar"
        :aria-valuenow="view.used"
        :aria-valuemin="0"
        :aria-valuemax="view.limit"
        :aria-label="`提醒条数 ${view.used} / ${view.limit}`"
      >
        <span class="aqb__fill" :style="{ width: `${view.percent}%` }" />
      </span>
      <span class="aqb__num">{{ view.text }}</span>
    </div>
    <p v-else class="aqb__num">{{ view.text }}</p>
    <p v-if="view.hint" class="aqb__hint">{{ view.hint }}</p>
  </div>
</template>

<style scoped lang="scss">
.aqb {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.aqb__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.aqb__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.aqb__track {
  flex: 0 1 120px;
  min-width: 64px;
  height: 6px;
  overflow: hidden;
  background: var(--bg-hover);
  border-radius: var(--radius-pill);
}

.aqb__fill {
  display: block;
  height: 100%;
  background: var(--brand-800);
  border-radius: var(--radius-pill);
  transition: width 200ms ease;
}

.aqb.is-near .aqb__fill,
.aqb.is-full .aqb__fill {
  background: var(--color-warning);
}

.aqb__num {
  margin: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.aqb.is-full .aqb__num {
  font-weight: 600;
  color: var(--brand-ink);
}

.aqb__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aqb.is-near .aqb__hint,
.aqb.is-full .aqb__hint {
  color: var(--brand-ink);
}
</style>
