<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  getManagerScore,
  type HtbrScorePayload,
  type ManagerScoreSource,
  type TtfundPayload
} from "@/api/products";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import ManagerScoreRadar from "./ManagerScoreRadar.vue";
import ManagerScoreTtfund from "./ManagerScoreTtfund.vue";
import { connectPath } from "./mgrModel";

/**
 * 经理评分 / 画像区块（2026-12-22 · 详情页「投资档案」内）。
 *
 * ## 数据通道：走用户自己的服务
 *
 * - 华泰经理评分（主源，通道：华泰柏瑞ETF，底层数据商：恒生聚源）—— 用户 API Key；
 * - 天天基金画像（第二源）—— 用户扫码登录态。
 *
 * 用户**没连接**对应服务时，后端返回 `status='not_connected'` 且不给数据；本组件
 * 只给「去连接」入口，不显示分数、不显示假数据。一个源都没连时整块降级成引导；
 * 接口本身失败（404 / 网络）则整块不渲染，不影响经理页其余区块。
 *
 * ## 持久化与刷新
 *
 * 后端已把每次成功拉取的结果持久化（不过期），本组件默认只读快照；右上角「刷新」
 * 传 `refresh=1` 重拉一次（消耗用户额度，故不自动刷新）。
 *
 * 展示细节拆在两个子组件里（单文件 ≤ 400 行）：
 * - `ManagerScoreRadar.vue` —— 华泰 7 轴雷达图 + 维度明细 + 脚注；
 * - `ManagerScoreTtfund.vue` —— 天天基金档案 / 业绩概览 / 1·3·5 年风险指标表。
 */
const props = defineProps<{ mgrCode: string }>();

const loading = ref(false);
const refreshing = ref(false);
const failed = ref(false);
const sources = ref<ManagerScoreSource[]>([]);
const activeProvider = ref<string | null>(null);

const connectedSources = computed(() => sources.value.filter(s => s.connected));
const activeSource = computed<ManagerScoreSource | null>(() => {
  const list = connectedSources.value;
  if (!list.length) return null;
  return list.find(s => s.provider === activeProvider.value) ?? list[0];
});
const sourceOptions = computed(() =>
  connectedSources.value.map(s => ({ label: s.label, value: s.provider }))
);
const activeTab = computed({
  get: () => activeSource.value?.provider ?? "",
  set: (value: string) => {
    activeProvider.value = value;
  }
});
const htbrPayload = computed<HtbrScorePayload | null>(() => {
  const s = activeSource.value;
  return s && s.provider === "htbr" && s.status === "ok"
    ? (s.payload as HtbrScorePayload)
    : null;
});
const ttPayload = computed<TtfundPayload | null>(() => {
  const s = activeSource.value;
  return s && s.provider === "ttfund" && s.status === "ok"
    ? (s.payload as TtfundPayload)
    : null;
});

function needsConnect(src: ManagerScoreSource): boolean {
  return src.status === "not_connected" || src.status === "auth_required";
}

async function load(force = false) {
  if (!props.mgrCode) return;
  if (force) refreshing.value = true;
  else loading.value = true;
  try {
    const res = await getManagerScore({
      mgr_code: props.mgrCode,
      refresh: force
    });
    sources.value = res.data?.sources ?? [];
    failed.value = false;
  } catch {
    // 接口失败（404 / 网络）：整块不渲染，不影响经理页其余区块
    if (!sources.value.length) failed.value = true;
  } finally {
    loading.value = false;
    refreshing.value = false;
  }
}

watch(
  () => props.mgrCode,
  () => {
    sources.value = [];
    activeProvider.value = null;
    failed.value = false;
    load();
  },
  { immediate: true }
);
</script>

<template>
  <section v-if="!failed" class="mgr-score">
    <div class="mgr-score__head">
      <h3 class="mgr-score__title">
        经理评分
        <button type="button" class="mgr-score__tip" aria-label="评分口径说明">
          <span class="mgr-score__tip-icon" aria-hidden="true">?</span>
          <span class="mgr-score__tip-body" role="tooltip">
            各维度为同类基金池中的百分位（越高越靠前）；不同维度的同类池大小不同，不可直接比较绝对差距。
          </span>
        </button>
      </h3>
      <SegmentedControl
        v-if="connectedSources.length > 1"
        v-model="activeTab"
        :options="sourceOptions"
        size="small"
        aria-label="经理评分数据源"
      />
      <button
        v-if="connectedSources.length"
        type="button"
        class="mgr-score__refresh"
        :disabled="loading || refreshing"
        @click="load(true)"
      >
        {{ refreshing ? "刷新中…" : "刷新" }}
      </button>
    </div>

    <p v-if="loading" class="mgr-score__hint">正在读取经理评分…</p>

    <!-- 一个源都没连接：降级为连接引导，不显示任何分数 -->
    <div v-else-if="!connectedSources.length" class="mgr-score__gate">
      <p class="mgr-score__gate-text">
        连接数据服务后可查看经理评分与画像（走你自己的额度）。
      </p>
      <div class="mgr-score__gate-links">
        <router-link
          v-for="s in sources"
          :key="s.provider"
          class="mgr-score__gate-link"
          :to="connectPath(s.connect_card)"
        >
          连接{{ s.label }}
        </router-link>
      </div>
    </div>

    <template v-else-if="activeSource">
      <p v-if="activeSource.status !== 'ok'" class="mgr-score__state">
        {{ activeSource.message || "暂无该经理的评分数据" }}
        <router-link
          v-if="needsConnect(activeSource)"
          class="mgr-score__state-link"
          :to="connectPath(activeSource.connect_card)"
        >
          去连接
        </router-link>
      </p>

      <ManagerScoreRadar v-else-if="htbrPayload" :payload="htbrPayload" />
      <ManagerScoreTtfund v-else-if="ttPayload" :payload="ttPayload" />

      <p
        v-if="activeSource.status === 'ok' && activeSource.message"
        class="mgr-score__note"
      >
        {{ activeSource.message }}
      </p>
    </template>
  </section>
</template>

<style lang="scss" scoped>
.mgr-score {
  margin-top: var(--space-loose);

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    align-items: center;
    margin-bottom: var(--space-3);
  }

  &__title {
    display: inline-flex;
    gap: var(--space-1);
    align-items: center;
    margin: 0;
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__tip {
    position: relative;
    display: inline-flex;
    align-items: center;
    padding: 0;
    cursor: help;
    background: transparent;
    border: 0;

    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
      border-radius: 50%;
    }
  }

  &__tip-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 14px;
    height: 14px;
    font-size: 10px;
    line-height: 1;
    color: var(--text-tertiary-ink);
    border: 1px solid var(--border-default);
    border-radius: 50%;
  }

  &__tip-body {
    position: absolute;
    top: calc(100% + 6px);
    left: 0;
    z-index: 20;
    display: none;
    width: max-content;
    max-width: 300px;
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-label);
    font-weight: 400;
    line-height: 1.6;
    color: var(--text-secondary);
    text-align: left;
    white-space: normal;
    background: var(--bg-card);
    border: 1px solid var(--border-default);
    border-radius: var(--radius-md);
    box-shadow: 0 4px 12px rgb(0 0 0 / 12%);
  }

  &__tip:hover &__tip-body,
  &__tip:focus &__tip-body,
  &__tip:focus-visible &__tip-body {
    display: block;
  }

  &__refresh {
    padding: 0 var(--space-2);
    margin-left: auto;
    font-size: var(--text-label);
    line-height: 22px;
    color: var(--brand-ink);
    cursor: pointer;
    background: var(--brand-100);
    border: 0;
    border-radius: var(--radius-pill);

    &:disabled {
      color: var(--text-tertiary-ink);
      cursor: default;
      background: var(--bg-muted);
    }

    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
    }
  }

  &__hint,
  &__note {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }

  &__note {
    color: var(--text-secondary);
  }

  &__gate {
    padding: var(--space-3) var(--space-4);
    background: var(--bg-soft);
    border-radius: var(--radius-md);
  }

  &__gate-text {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__gate-links {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  &__gate-link,
  &__state-link {
    padding: 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 22px;
    color: var(--brand-ink);
    text-decoration: none;
    background: var(--brand-100);
    border-radius: var(--radius-pill);

    &:hover {
      background: var(--brand-200, var(--brand-100));
    }

    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
    }
  }

  &__state {
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }
}
</style>
