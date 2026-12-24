<!-- 首页左栏「策略信号」卡（设计 §4.2）：实时诊断三态，失败与空态分开。 -->
<template>
  <CardBlock class="welcome-signal flex-1 card-hover">
    <p class="mb-4 text-sm font-bold text-[var(--text-secondary)]">
      {{ SIGNAL_FEED_TEXTS.homeTitle }}
    </p>
    <p
      v-if="loading"
      role="status"
      class="text-xs text-[var(--text-tertiary-ink)]"
    >
      {{ SIGNAL_FEED_TEXTS.loading }}
    </p>
    <div
      v-else-if="error"
      role="alert"
      class="flex items-center gap-2 text-xs text-[var(--text-secondary)]"
    >
      <span>{{ SIGNAL_FEED_TEXTS.homeError }}</span>
      <button
        type="button"
        class="cursor-pointer border-0 bg-transparent p-0 text-[var(--brand-ink)] underline"
        @click="emit('retry')"
      >
        {{ SIGNAL_FEED_TEXTS.retry }}
      </button>
    </div>
    <template v-else-if="items.length">
      <ul class="m-0 flex list-none flex-col gap-3 p-0">
        <li v-for="item in items" :key="item.key">
          <button
            type="button"
            class="welcome-signal__row flex w-full cursor-pointer items-center gap-2.5 border-0 bg-transparent p-0 text-left"
            :title="item.actionLabel"
            @click="router.push(item.path)"
          >
            <span
              class="welcome-signal__dot h-1.5 w-1.5 shrink-0 rounded-full"
              aria-hidden="true"
            />
            <span
              class="min-w-0 truncate text-xs leading-5 text-[var(--text-secondary)]"
            >
              {{ item.name }} · {{ item.actionDisplay }}
            </span>
            <span
              class="min-w-0 shrink truncate text-xs text-[var(--text-tertiary-ink)]"
            >
              {{ item.strategyName }}
            </span>
            <span
              class="ml-auto shrink-0 text-xs tabular-nums text-[var(--text-tertiary-ink)]"
            >
              {{ item.timeText }}
            </span>
          </button>
        </li>
      </ul>
      <p
        v-if="total > items.length"
        class="mt-2 text-xs text-[var(--text-tertiary-ink)]"
      >
        {{ SIGNAL_FEED_TEXTS.more(total - items.length) }}
      </p>
    </template>
    <p v-else class="py-6 text-center text-xs text-[var(--text-tertiary-ink)]">
      {{
        emptyKind === "no-holdings"
          ? SIGNAL_FEED_TEXTS.emptyNoHoldings
          : SIGNAL_FEED_TEXTS.homeEmpty
      }}
    </p>
  </CardBlock>
</template>
<script setup lang="ts">
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import { SIGNAL_FEED_TEXTS } from "@/views/asset/strategy-config/components/diagnosisModel";
import type { SignalFeedItem } from "@/views/asset/strategy-config/components/strategySignalFeed";
import type { SignalFeedEmptyKind } from "@/composables/useStrategySignalFeed";
defineOptions({ name: "WelcomeSignalFeed" });
defineProps<{
  items: SignalFeedItem[];
  loading: boolean;
  error: boolean;
  emptyKind: SignalFeedEmptyKind;
  total: number;
}>();
const emit = defineEmits<{ (e: "retry"): void }>();
const router = useRouter();
</script>

<style lang="scss" scoped>
.welcome-signal {
  &__row:hover {
    opacity: 0.85;
  }

  &__row:focus-visible {
    outline: none;
    border-radius: var(--radius-sm);
    box-shadow: var(--focus-ring);
  }

  &__dot {
    background-color: var(--brand-700);
  }
}
</style>
