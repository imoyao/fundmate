<script setup lang="ts">
import { computed } from "vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { ManagerProfileResult } from "@/api/products/manager";

/**
 * 基金经理速览的「代表作 / 年化」（#1864）。
 *
 * 代表作的口径统一在后端 `services/manager/representative_fund.py`
 * （`pick_manager_representative`）：只取权益类、在任满 1 年、任期区间净值年化、
 * 年化差 ≤3pp 时独管优先。**本组件不排序、不筛选、不重算**——只渲染后端给的那一格，
 * 避免界面出现第二个「代表作」。
 *
 * 口径说明**不进页面**（owner：「我不喜欢页面那么多解释性文字」）：数字下面不写
 * 「在任满 1 年 · 权益优先 · 任期年化」，只放一枚问号，悬停才展开。
 * 数据缺失一律不渲染对应条目（不写「—」占位），整块无内容则不出区块。
 */
defineOptions({ name: "QuickViewManagerSection" });

const props = defineProps<{
  loading: boolean;
  profile: ManagerProfileResult | null;
}>();

const representative = computed(() => props.profile?.representative ?? null);

/** 后端年化是**小数**（0.12 = 12%），前端只做格式化 */
const annualized = computed(() => {
  const raw = representative.value?.annualized_return;
  return typeof raw === "number" && isFinite(raw) ? raw * 100 : null;
});

const tenure = computed(() => props.profile?.tenure_display?.text ?? null);

const hasContent = computed(
  () =>
    Boolean(representative.value?.fund_code) ||
    annualized.value != null ||
    tenure.value != null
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
        <div v-if="representative?.fund_code" class="pd-row">
          <dt class="pd-row__label">代表作</dt>
          <dd class="pd-row__value">
            <span class="qvm-fund">{{ representative.fund_name }}</span>
          </dd>
        </div>
        <div v-if="annualized != null" class="pd-row">
          <dt class="pd-row__label">任期年化</dt>
          <dd
            class="pd-row__value"
            :class="annualized >= 0 ? 'qvm--rise' : 'qvm--fall'"
          >
            {{ signedPct(annualized) }}
            <BasisTip
              :text="representative?.basis ?? ''"
              aria-label="代表作与任期年化口径说明"
            />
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
