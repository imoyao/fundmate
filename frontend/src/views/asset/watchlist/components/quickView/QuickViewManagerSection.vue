<script setup lang="ts">
import { computed } from "vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { ManagerProfileResult } from "@/api/products/manager";

/**
 * 基金经理速览的「代表作 / 年化」（#1864）。
 *
 * 用户反馈：经理抽屉原来只显示公司名，而且头部已经有一次、正文「公司」分区又一次，
 * 重复且没有决策价值。这里改成展示代表作（在管基金）与任职年化，公司名仅在头部保留一次。
 *
 * 数据缺失一律不渲染对应条目（不写「—」占位），整块无内容则不出区块。
 */
defineOptions({ name: "QuickViewManagerSection" });

const props = defineProps<{
  loading: boolean;
  profile: ManagerProfileResult | null;
}>();

/** 代表作：优先 is_classic，缺失时取在任基金（封面口径不依赖 is_classic，实测该标记覆盖低） */
const funds = computed(() => {
  const list = props.profile?.funds ?? [];
  const classic = list.filter(f => f.is_classic);
  const source = classic.length ? classic : list.filter(f => f.is_active);
  return source.slice(0, 5);
});

const annualized = computed(() => {
  const raw = props.profile?.fof_tenure_annualized;
  return typeof raw === "number" && isFinite(raw) ? raw : null;
});

const tenure = computed(() => props.profile?.tenure_display?.text ?? null);

const hasContent = computed(
  () =>
    funds.value.length > 0 || annualized.value != null || tenure.value != null
);

function signedPct(v: number): string {
  return `${v > 0 ? "+" : ""}${v.toFixed(2)}%`;
}
</script>

<template>
  <DrawerSection v-if="loading || hasContent" title="代表作与业绩">
    <p v-if="loading" class="pd-hint">加载中…</p>
    <template v-else>
      <dl class="pd-list">
        <div v-if="tenure" class="pd-row">
          <dt class="pd-row__label">从业年限</dt>
          <dd class="pd-row__value">{{ tenure }}</dd>
        </div>
        <div v-if="annualized != null" class="pd-row">
          <dt class="pd-row__label">任职年化</dt>
          <dd
            class="pd-row__value"
            :class="annualized >= 0 ? 'qvm--rise' : 'qvm--fall'"
          >
            {{ signedPct(annualized) }}
          </dd>
        </div>
        <div v-if="funds.length" class="pd-row">
          <dt class="pd-row__label">代表基金</dt>
          <dd class="pd-row__value">
            <span
              v-for="f in funds"
              :key="f.fund_code"
              class="qvm-fund"
              :title="f.name"
              >{{ f.name }}</span
            >
          </dd>
        </div>
      </dl>
    </template>
  </DrawerSection>
</template>

<style scoped lang="scss">
.qvm--rise {
  color: var(--color-rise-ink);
}

.qvm--fall {
  color: var(--color-fall-ink);
}

.qvm-fund {
  display: inline-block;
  margin-right: var(--space-2);
  color: var(--text-secondary);
}

.pd-row {
  flex-wrap: wrap;
}
</style>
