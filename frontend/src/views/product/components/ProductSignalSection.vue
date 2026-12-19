<!-- 详情页「策略信号」区块：单标的诊断，`state_since` 缺省时不渲染「自 X 日起」。 -->
<template>
  <section v-if="enabled" id="nav-signal" class="product-signal">
    <CardBlock>
      <SectionHeader :title="SIGNAL_FEED_TEXTS.detailTitle" />
      <p v-if="loading" role="status" class="product-signal__state py-4">
        {{ SIGNAL_FEED_TEXTS.loading }}
      </p>
      <div v-else-if="error" role="alert" class="product-signal__state py-4">
        <span>{{ SIGNAL_FEED_TEXTS.detailError }}</span>
        <button
          type="button"
          class="product-signal__retry cursor-pointer border-0 bg-transparent p-0 text-[var(--brand-ink)]"
          @click="load"
        >
          {{ SIGNAL_FEED_TEXTS.retry }}
        </button>
      </div>
      <ul v-else-if="feedItems.length" class="m-0 list-none p-0">
        <li
          v-for="item in feedItems"
          :key="item.key"
          class="product-signal__row relative rounded px-3 py-2"
          :class="{ 'is-highlight': item.strategyCode === highlighted }"
          :title="item.actionLabel"
        >
          <p class="m-0 flex items-baseline gap-2">
            <span class="product-signal__strategy text-[var(--text-primary)]">
              {{ item.strategyName }}
            </span>
            <span
              class="product-signal__action text-[var(--text-secondary)]"
              :class="item.action"
            >
              {{ item.actionDisplay }}
            </span>
            <span
              class="product-signal__time ml-auto tabular-nums text-[var(--text-tertiary-ink)]"
            >
              {{ item.timeText }}
            </span>
          </p>
          <p class="product-signal__explain">{{ item.actionExplain }}</p>
          <p v-if="item.sinceText" class="product-signal__since">
            {{ item.sinceText }}
          </p>
        </li>
      </ul>
      <p v-else class="product-signal__state">
        {{ SIGNAL_FEED_TEXTS.detailEmpty }}
      </p>
    </CardBlock>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { ProductResolveResult } from "@/api/products";
import {
  getEngineDiagnosisForSymbol,
  getEngineStrategies,
  type DiagnosisItem,
  type EngineStrategyMeta
} from "@/api/strategyEngine";
import { toSignalFeedItems } from "@/views/asset/strategy-config/components/strategySignalFeed";
import { SIGNAL_FEED_TEXTS } from "@/views/asset/strategy-config/components/diagnosisModel";

const props = defineProps<{ product: ProductResolveResult }>();
const route = useRoute();
const SIGNAL_TYPES = ["fund", "stock", "etf"];
/** 品类门控：没有持仓净值序列的品类整块不渲染（manager / index / portfolio） */
const enabled = computed(() => SIGNAL_TYPES.includes(props.product.asset_type));
const loading = ref(false);
const error = ref(false);
const raw = ref<DiagnosisItem[]>([]);
const strategies = ref<EngineStrategyMeta[]>([]);
const highlighted = ref<string | null>(null);
const feedItems = computed(
  () => toSignalFeedItems(raw.value, strategies.value, 20).items
);
let token = 0;
let highlightTimer: ReturnType<typeof setTimeout> | null = null;
/** 加载完成后高亮 `?strategy=` 命中的行 1.2s；命中不了就什么都不做 */
function highlightFromQuery() {
  if (highlightTimer) clearTimeout(highlightTimer);
  const value = route.query.strategy;
  const target = typeof value === "string" ? value : (value?.[0] ?? "");
  const hit = feedItems.value.some(item => item.strategyCode === target);
  highlighted.value = target && hit ? target : null;
  highlightTimer = highlighted.value
    ? setTimeout(() => (highlighted.value = null), 1200)
    : null;
}
async function load() {
  if (!enabled.value) return;
  // 请求令牌：切标的时旧响应后到，不得覆盖新标的
  const current = ++token;
  loading.value = true;
  error.value = false;
  const [diagnosis, metas] = await Promise.allSettled([
    getEngineDiagnosisForSymbol(props.product.symbol),
    getEngineStrategies()
  ]);
  if (current !== token) return;
  const data = diagnosis.status === "fulfilled" ? diagnosis.value.data : null;
  error.value = diagnosis.status === "rejected";
  // symbol 分支不填 name / asset_type，用 resolve 结果覆盖（是事实，不是猜）
  const row = data && {
    ...data,
    name: props.product.display_name || data.symbol,
    asset_type: props.product.asset_type
  };
  raw.value = row ? [row] : [];
  // 策略名只是附加信息：失败回退 code，不连累诊断结果
  strategies.value =
    metas.status === "fulfilled" ? (metas.value.data ?? []) : [];
  loading.value = false;
  if (!error.value) highlightFromQuery();
}
watch(() => props.product.symbol, load, { immediate: true });
watch(() => route.query.strategy, highlightFromQuery);
onBeforeUnmount(() => highlightTimer && clearTimeout(highlightTimer));
</script>

<style lang="scss" scoped>
.product-signal {
  font-size: var(--text-label);

  &__row.is-highlight {
    background: var(--bg-soft);

    &::before {
      position: absolute;
      top: 0;
      bottom: 0;
      left: 0;
      width: 2px;
      content: "";
      background: var(--brand-700);
    }
  }

  &__state,
  &__explain,
  &__since {
    margin: 0;
    color: var(--text-tertiary-ink);
  }

  &__action.reduce,
  &__action.sell {
    color: var(--color-warning-ink);
  }
}
</style>
