<!--
  消息中心顶部的「当前策略信号」区块（docs/design/strategy-diagnosis-in-notifications.md §4.1）。
  它是「现在是什么状态」，与下方分段（过去的消息）不并列：不参与分段计数，
  也不受 `?focus=` 影响。失败与空态必须分开渲染，禁止用空态文案兜住失败。
-->
<template>
  <CardBlock class="notice-signal">
    <SectionHeader :title="SIGNAL_FEED_TEXTS.sectionTitle">
      <template #action>
        <RouterLink class="notice-signal__link" to="/asset/strategies">
          {{ SIGNAL_FEED_TEXTS.sectionAction }}
        </RouterLink>
      </template>
    </SectionHeader>
    <p
      v-if="loading"
      role="status"
      class="notice-signal__state flex items-center gap-2 py-4 text-[length:var(--text-label)] text-[var(--text-tertiary-ink)]"
    >
      {{ SIGNAL_FEED_TEXTS.loading }}
    </p>
    <div
      v-else-if="error"
      role="alert"
      class="notice-signal__state flex items-center gap-2 py-4 text-[length:var(--text-label)] text-[var(--text-tertiary-ink)]"
    >
      <span>{{ SIGNAL_FEED_TEXTS.error }}</span>
      <button
        type="button"
        class="notice-signal__link cursor-pointer border-0 bg-transparent p-0"
        @click="load"
      >
        {{ SIGNAL_FEED_TEXTS.retry }}
      </button>
    </div>
    <template v-else-if="items.length">
      <ul class="m-0 list-none p-0">
        <li v-for="item in items" :key="item.key">
          <button
            type="button"
            class="notice-signal__row grid min-h-11 w-full cursor-pointer grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-2 rounded border-0 bg-transparent px-2 text-left text-[length:var(--text-label)] text-[var(--text-primary)] transition-colors"
            :title="item.actionLabel"
            @click="router.push(item.path)"
          >
            <span class="truncate">
              {{ item.name }} · {{ item.strategyName }}
            </span>
            <span
              class="notice-signal__action whitespace-nowrap text-[var(--text-secondary)]"
              :class="{ 'is-alert': isAlert(item.action) }"
            >
              {{ item.actionDisplay }}
            </span>
            <span
              class="tabular-nums whitespace-nowrap text-[var(--text-tertiary-ink)]"
            >
              {{ item.timeText }}
            </span>
          </button>
        </li>
      </ul>
      <p
        v-if="total > items.length"
        class="notice-signal__more mt-2 text-[length:var(--text-label)] text-[var(--text-tertiary-ink)]"
      >
        {{ SIGNAL_FEED_TEXTS.more(total - items.length) }}
      </p>
    </template>
    <p
      v-else
      class="notice-signal__empty py-4 text-center text-[length:var(--text-label)] text-[var(--text-tertiary-ink)]"
    >
      {{
        emptyKind === "no-holdings"
          ? SIGNAL_FEED_TEXTS.emptyNoHoldings
          : SIGNAL_FEED_TEXTS.empty
      }}
    </p>
  </CardBlock>
</template>

<script setup lang="ts">
import { onMounted } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { useStrategySignalFeed } from "@/composables/useStrategySignalFeed";
import { SIGNAL_FEED_TEXTS } from "@/views/asset/strategy-config/components/diagnosisModel";
import type { SignalAction } from "@/api/strategyEngine";

defineOptions({ name: "NotificationSignalBlock" });

const router = useRouter();
const { loading, error, items, total, emptyKind, load } =
  useStrategySignalFeed(5);
/** 减仓 / 离场是「需要看一眼」的状态词，用告警文字级色；其余保持中性 */
const isAlert = (action: SignalAction) =>
  action === "reduce" || action === "sell";

onMounted(() => void load());
</script>

<style lang="scss" scoped>
.notice-signal {
  &__link {
    font-size: var(--text-label);
    color: var(--brand-ink);
  }

  &__link:focus-visible {
    outline: none;
    border-radius: var(--radius-sm);
    box-shadow: var(--focus-ring);
  }

  &__row:hover {
    background: var(--bg-soft);
  }

  &__row:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }

  &__action.is-alert {
    color: var(--color-warning-ink);
  }
}
</style>
