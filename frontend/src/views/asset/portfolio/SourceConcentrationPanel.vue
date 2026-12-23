<!--
  组合同源集中（#1943 P0）：同一基金经理 / 同一管理人合计权重。
  阈值：经理 >40% 红 / >25% 黄，管理人 >60% 红 / >40% 黄；仅组内基金数 ≥2 时诊断。
  与「持仓重叠度」的分工：重叠度看共同重仓股，本面板看管理/投研是否同源。

  #1943 P1 追加两块事实（同一端点下发，不再另开接口）：
  - **权重集中度**：HHI / 有效基金数 / Top1·Top3，Top1 档位复用再平衡客观参考的 20/35 档；
  - **穿透股票仓位**：Σ 权重 × 基金股票仓位，分母固定为全部持仓市值（覆盖率如实披露）。
  另含**结构清单**（#1943 P1 收口）：把上面几块事实汇总成红黄绿阈值诊断表，
  只做汇总不给总分、缺数记「数据不足」。
-->
<template>
  <div class="source-panel">
    <SectionHeader
      title="同源集中"
      :info="headerInfo"
      info-label="同源集中口径说明"
    />

    <CardBlock>
      <p v-if="loading" class="source-panel__hint" role="status">
        同源集中计算中…
      </p>

      <div v-else-if="error" class="source-panel__error" role="alert">
        <span>同源集中数据加载失败</span>
        <el-button text size="small" @click="load">重试</el-button>
      </div>

      <p v-else-if="degraded" class="source-panel__hint">
        同源集中暂时取不到（持仓聚合失败），稍后重试
      </p>

      <template v-else>
        <p v-if="!data?.fund_count" class="source-panel__hint">
          暂无可分析的基金持仓
        </p>
        <template v-else>
          <section class="source-panel__block">
            <h3 class="source-panel__title">同一基金经理</h3>
            <p v-if="!managerBlock?.available" class="source-panel__hint">
              {{ managerBlock?.reason ?? "暂无经理数据" }}
            </p>
            <p
              v-else-if="!managerBlock.groups.length"
              class="source-panel__hint"
            >
              组内基金数不足
              {{ managerBlock.thresholds.min_funds }} 只，未形成同源集中诊断
            </p>
            <ul v-else class="source-panel__groups">
              <li
                v-for="group in managerBlock.groups"
                :key="group.group_id"
                class="source-panel__group"
              >
                <div class="source-panel__row">
                  <span class="source-panel__name">{{ group.name }}</span>
                  <span
                    class="source-panel__weight"
                    :class="`is-${group.level}`"
                  >
                    {{ formatPct(group.exposure_pct) }}
                  </span>
                </div>
                <p class="source-panel__detail">
                  {{ group.fund_count }} 只基金：{{
                    group.funds.map(f => f.fund_name ?? f.fund_code).join("、")
                  }}
                </p>
              </li>
            </ul>
            <p v-if="managerBlock?.available" class="source-panel__meta">
              覆盖持仓权重 {{ formatPct(managerBlock.coverage_pct) }} · 阈值 红
              &gt;{{ managerBlock.thresholds.red_pct }}% / 黄 &gt;{{
                managerBlock.thresholds.yellow_pct
              }}%
            </p>
          </section>

          <section class="source-panel__block">
            <h3 class="source-panel__title">同一管理人</h3>
            <p v-if="!companyBlock?.available" class="source-panel__hint">
              {{ companyBlock?.reason ?? "暂无管理人数据" }}
            </p>
            <p
              v-else-if="!companyBlock.groups.length"
              class="source-panel__hint"
            >
              组内基金数不足
              {{ companyBlock.thresholds.min_funds }} 只，未形成同源集中诊断
            </p>
            <ul v-else class="source-panel__groups">
              <li
                v-for="group in companyBlock.groups"
                :key="group.group_id"
                class="source-panel__group"
              >
                <div class="source-panel__row">
                  <span class="source-panel__name">{{ group.name }}</span>
                  <span
                    class="source-panel__weight"
                    :class="`is-${group.level}`"
                  >
                    {{ formatPct(group.exposure_pct) }}
                  </span>
                </div>
                <p class="source-panel__detail">
                  {{ group.fund_count }} 只基金：{{
                    group.funds.map(f => f.fund_name ?? f.fund_code).join("、")
                  }}
                </p>
              </li>
            </ul>
            <p v-if="companyBlock?.available" class="source-panel__meta">
              覆盖持仓权重 {{ formatPct(companyBlock.coverage_pct) }} · 阈值 红
              &gt;{{ companyBlock.thresholds.red_pct }}% / 黄 &gt;{{
                companyBlock.thresholds.yellow_pct
              }}%
            </p>
          </section>

          <SourceConcentrationMetrics
            :weight="weightBlock"
            :equity="equityBlock"
          />

          <StructureChecklist :checklist="checklistBlock" />

          <p class="source-panel__disclaimer">{{ data?.disclaimer }}</p>
        </template>
      </template>
    </CardBlock>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SourceConcentrationMetrics from "./SourceConcentrationMetrics.vue";
import StructureChecklist from "./StructureChecklist.vue";
import {
  getPortfolioSourceConcentration,
  type PortfolioSourceConcentrationData
} from "@/api/holdingOverlap";

defineOptions({ name: "SourceConcentrationPanel" });

const props = defineProps<{
  ledgerId?: number;
  portfolioId?: number;
}>();

const data = ref<PortfolioSourceConcentrationData | null>(null);
const loading = ref(false);
const error = ref(false);

const degraded = computed(() => data.value?.degraded === true);
const managerBlock = computed(() => data.value?.manager_concentration ?? null);
const companyBlock = computed(() => data.value?.company_concentration ?? null);
const weightBlock = computed(
  () => data.value?.fund_weight_concentration ?? null
);
const equityBlock = computed(() => data.value?.equity_exposure ?? null);
const checklistBlock = computed(() => data.value?.structure_checklist ?? null);

/** 口径说明 = 一段固定口径 + 后端 caveats（design.md：口径与 caveats 进问号，不铺正文） */
const BASE_INFO =
  "按当前持仓市值汇总同一基金经理 / 同一管理人的合计权重，仅在组内基金数不少于 2 只时诊断；共管基金计入每位在任经理，各组之和可能超过 100%。";
const headerInfo = computed(() => {
  const caveats = data.value?.caveats ?? [];
  return [BASE_INFO, ...caveats].join(" ");
});

function formatPct(value: number | null | undefined): string {
  return value == null ? "—" : `${value.toFixed(2)}%`;
}

async function load() {
  loading.value = true;
  error.value = false;
  try {
    const res = await getPortfolioSourceConcentration({
      ledger_id: props.ledgerId,
      portfolio_id: props.portfolioId
    });
    data.value = res.data;
  } catch {
    data.value = null;
    error.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(load);
watch(() => [props.ledgerId, props.portfolioId], load);
</script>

<style scoped>
.source-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  font-size: var(--text-label);
}

.source-panel__block {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-default);
}

.source-panel__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-secondary);
}

.source-panel__hint,
.source-panel__detail,
.source-panel__meta,
.source-panel__disclaimer {
  margin: 0;
  color: var(--text-tertiary-ink);
}

.source-panel__groups {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.source-panel__row {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.source-panel__name {
  font-weight: 600;
  color: var(--text-primary);
}

.source-panel__weight {
  font-variant-numeric: tabular-nums;
}

.source-panel__weight.is-red {
  color: var(--color-danger-ink);
}

.source-panel__weight.is-yellow {
  color: var(--color-warning-ink);
}

.source-panel__weight.is-ok {
  color: var(--text-primary);
}

.source-panel__error {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  color: var(--color-danger-ink);
}

.source-panel__disclaimer {
  font-weight: 600;
  color: var(--text-secondary);
}
</style>
