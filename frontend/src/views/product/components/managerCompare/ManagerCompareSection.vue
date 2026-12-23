<!--
  基金经理横向对比区块（#1945 · #1941 P1 的欠账）。

  「换谁 / 谁更好」是用户自己要做的判断，本区块只把**客观数值并排**：风格 DNA、代表作
  业绩与风险、同类分位、管理规模与资历、重仓重叠、风格漂移。不排序、不算胜出项数、
  不出方向性结论（D112）。

  数据源只有后端 `/api/products/manager-compare/`（口径全部在
  `services/manager/manager_compare.py`，与经理详情页/基金对比/holding_overlap 同源），
  前端不做二次口径换算；缺数一律「—」，缺数原因由后端 reason 给出。
-->
<script setup lang="ts">
import { computed, watch } from "vue";
import { RouterLink } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { productRoute } from "@/utils/productIdentity";
import ManagerComparePicker from "./ManagerComparePicker.vue";
import ManagerCompareMatrices from "./ManagerCompareMatrices.vue";
import ManagerCompareDrift from "./ManagerCompareDrift.vue";
import ManagerCompareOverlap from "./ManagerCompareOverlap.vue";
import { useManagerCompare } from "./useManagerCompare";
import {
  hasCompareData,
  representativeView,
  styleLabelsText,
  DASH,
  MAX_MANAGERS
} from "./managerCompareModel";

defineOptions({ name: "ManagerCompareSection" });

const props = defineProps<{
  /** 当前详情页这位经理的 mgr_code（默认已选，可移除） */
  mgrCode: string;
}>();

const cmp = useManagerCompare(props.mgrCode);

const managers = computed(() => cmp.data.value?.managers ?? []);
const overlaps = computed(() => cmp.data.value?.overlaps ?? []);
const showData = computed(() => hasCompareData(cmp.data.value));

const HEADER_INFO =
  "数值与经理详情页 / 基金对比 / 持仓重叠同一口径：代表作按同一选择判据、风格标签同一批持仓、" +
  "风险快照同一张表、重仓重叠沿用 full 优先与口径不混算。只给事实，不排序也不做推荐。";

watch(
  () => props.mgrCode,
  code => {
    const normalized = (code || "").trim().toLowerCase();
    if (!normalized) return;
    if (!cmp.contains(normalized)) cmp.toggle(normalized);
  }
);
</script>

<template>
  <CardBlock class="mc-section">
    <SectionHeader
      title="经理横向对比"
      :info="HEADER_INFO"
      info-label="经理横向对比口径说明"
    />

    <div class="mc-section__picker">
      <ManagerComparePicker
        :codes="cmp.codes.value"
        :full="cmp.codes.value.length >= MAX_MANAGERS"
        @add="cmp.toggle"
        @remove="cmp.toggle"
      />
      <button
        type="button"
        class="mc-section__run"
        :disabled="!cmp.ready.value || cmp.loading.value"
        @click="cmp.load"
      >
        {{ cmp.loading.value ? "对比中…" : "开始对比" }}
      </button>
    </div>

    <p v-if="cmp.hint.value" class="mc-section__hint" role="status">
      {{ cmp.hint.value }}
    </p>

    <div v-if="cmp.failed.value" class="mc-section__error" role="alert">
      <span>对比数据暂时取不到，请稍后重试</span>
      <button type="button" class="mc-section__retry" @click="cmp.load">
        重试
      </button>
    </div>

    <p
      v-else-if="cmp.loading.value && !managers.length"
      class="mc-section__hint"
      role="status"
    >
      正在对比这几位经理的持仓与业绩…
    </p>

    <template v-else-if="showData">
      <section class="mc-section__cards">
        <article
          v-for="manager in managers"
          :key="manager.mgr_code"
          class="mc-section__card"
        >
          <header class="mc-section__card-head">
            <RouterLink
              class="mc-section__name"
              :to="
                productRoute({
                  assetType: 'manager',
                  symbol: `MGR_${manager.mgr_code}`
                })
              "
            >
              {{ manager.name }}
            </RouterLink>
            <span class="mc-section__company">{{
              manager.company ?? DASH
            }}</span>
          </header>

          <p class="mc-section__rep">
            <template v-if="representativeView(manager).hasFund">
              代表作
              <RouterLink
                class="mc-section__fund"
                :to="
                  productRoute({
                    assetType: 'fund',
                    symbol: representativeView(manager).fundCode
                  })
                "
              >
                {{ representativeView(manager).fundName }}
              </RouterLink>
            </template>
            <span v-else class="mc-section__muted">暂无代表作</span>
          </p>
          <p class="mc-section__rep-meta">
            任期年化 {{ representativeView(manager).annualizedText }} · 任期
            {{ representativeView(manager).tenureText }}
          </p>

          <p v-if="styleLabelsText(manager).length" class="mc-section__styles">
            <span
              v-for="label in styleLabelsText(manager)"
              :key="label"
              class="mc-section__style"
            >
              {{ label }}
            </span>
          </p>
          <p v-else class="mc-section__muted">暂无风格标签</p>
        </article>
      </section>

      <ManagerCompareMatrices
        :managers="managers"
        :directions="cmp.data.value?.metric_directions ?? {}"
        :basis="cmp.data.value?.comparison_basis ?? 'percentile'"
      />

      <ManagerCompareOverlap :managers="managers" :overlaps="overlaps" />
      <ManagerCompareDrift :managers="managers" />

      <p class="mc-section__disclaimer">
        {{ cmp.data.value?.disclaimer }}
      </p>
    </template>

    <p v-else-if="cmp.ready.value" class="mc-section__hint">
      选择至少 2 位经理后开始对比
    </p>
  </CardBlock>
</template>

<style lang="scss" scoped>
.mc-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.mc-section__picker {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: flex-start;
}

.mc-section__run {
  padding: 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 28px;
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

.mc-section__hint,
.mc-section__muted,
.mc-section__disclaimer {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mc-section__error {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-label);
  color: var(--color-fall-ink);
}

.mc-section__retry {
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--brand-ink);
  cursor: pointer;
  background: var(--brand-100);
  border: 0;
  border-radius: var(--radius-pill);
}

.mc-section__cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--space-3);
}

.mc-section__card {
  padding: var(--space-3);
  background: var(--bg-soft);
  border-radius: var(--radius-md);
}

.mc-section__card-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
}

.mc-section__name {
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
  text-decoration: none;

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
  }
}

.mc-section__company,
.mc-section__rep,
.mc-section__rep-meta {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mc-section__rep-meta {
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.mc-section__fund {
  color: var(--brand-ink);
  text-decoration: none;

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
  }
}

.mc-section__styles {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin: var(--space-2) 0 0;
}

.mc-section__style {
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-pill);
}

.mc-section__disclaimer {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-light);
}
</style>
