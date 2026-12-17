<!--
  自选体检 · 深度页面（2026-12-17 重构）
  替代自选页内的下拉事实卡：默认只列异常基金，其余（正常 / 数据不足）折叠。
  只陈述可核对事实，不给出买卖建议。数据全来自本地快照，请求路径零外部调用。
-->
<script setup lang="ts">
import { useRouter } from "vue-router";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import CheckupTable from "./components/CheckupTable.vue";
import { useFundCheckup } from "./composables/useFundCheckup";

defineOptions({ name: "AssetFundCheckup" });

const router = useRouter();
const {
  data,
  loading,
  failed,
  load,
  groups,
  abnormalRows,
  abnormalTotal,
  abnormalPage,
  pageSize,
  othersExpanded,
  othersTab,
  othersRows,
  othersTotal,
  othersPage,
  selectedLabels,
  toggleLabel,
  switchOthersTab
} = useFundCheckup();

const FILTER_LABELS = [
  "近三年最大回撤较大",
  "同类表现靠后",
  "最新规模偏小",
  "在管经理任期较短"
];

function goDetail(code: string) {
  router.push(`/fund/${code}`);
}
</script>

<template>
  <div class="checkup-page min-h-full">
    <PageHeaderBar
      title="自选体检"
      subtitle="基于你的持仓与自选，只列值得关注的事实，不给出买卖建议"
    />

    <div class="checkup-page__shell">
      <PageSkeleton v-if="loading && !data" :cards="1" :table-rows="6" />

      <template v-else-if="failed">
        <CardBlock>
          <p class="checkup-page__hint">体检数据暂时取不到，请稍后重试。</p>
          <el-button @click="load">重试</el-button>
        </CardBlock>
      </template>

      <template v-else-if="data">
        <CardBlock>
          <div class="checkup-page__summary">
            <span>已看 {{ data.coverage.requested }} 只</span>
            <span>异常 {{ data.coverage.abnormal }} 只</span>
            <span>有指标 {{ data.coverage.with_metrics }} 只</span>
            <span>暂无指标 {{ data.coverage.missing }} 只</span>
          </div>

          <div v-if="groups.abnormal.length" class="checkup-page__filters">
            <span class="checkup-page__filter-label">按标签筛选</span>
            <button
              v-for="label in FILTER_LABELS"
              :key="label"
              type="button"
              class="checkup-page__chip"
              :class="{ 'is-active': selectedLabels.includes(label) }"
              :aria-pressed="selectedLabels.includes(label)"
              @click="toggleLabel(label)"
            >
              {{ label }}
            </button>
          </div>

          <h2 class="checkup-page__section-title">
            需要关注（{{ abnormalTotal }}）
          </h2>
          <p v-if="!abnormalRows.length" class="checkup-page__hint">
            当前筛选下没有异常基金。
          </p>
          <CheckupTable
            v-else
            :rows="abnormalRows"
            :total="abnormalTotal"
            :page="abnormalPage"
            :page-size="pageSize"
            @page-change="abnormalPage = $event"
            @open="goDetail"
          />

          <el-collapse v-model="othersExpanded" class="checkup-page__others">
            <el-collapse-item name="others">
              <template #title>
                其余 {{ groups.normal.length + groups.missing.length }} 只（正常
                / 数据不足）
              </template>
              <div class="checkup-page__tabs">
                <button
                  type="button"
                  class="checkup-page__chip"
                  :class="{ 'is-active': othersTab === 'missing' }"
                  @click="switchOthersTab('missing')"
                >
                  数据不足（{{ groups.missing.length }}）
                </button>
                <button
                  type="button"
                  class="checkup-page__chip"
                  :class="{ 'is-active': othersTab === 'normal' }"
                  @click="switchOthersTab('normal')"
                >
                  正常（{{ groups.normal.length }}）
                </button>
              </div>
              <p v-if="!othersRows.length" class="checkup-page__hint">
                这一组没有基金。
              </p>
              <CheckupTable
                v-else
                :rows="othersRows"
                :total="othersTotal"
                :page="othersPage"
                :page-size="pageSize"
                @page-change="othersPage = $event"
                @open="goDetail"
              />
            </el-collapse-item>
          </el-collapse>

          <p
            v-for="note in data.caveats"
            :key="note"
            class="checkup-page__note"
          >
            {{ note }}
          </p>
        </CardBlock>
      </template>
    </div>
  </div>
</template>

<style scoped>
.checkup-page__shell {
  max-width: var(--layout-content-width);
  padding: var(--space-4);
}

.checkup-page__summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  color: var(--text-secondary);
}

.checkup-page__filters,
.checkup-page__tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-4);
}

.checkup-page__filter-label {
  color: var(--text-tertiary-ink);
}

.checkup-page__chip {
  padding: var(--space-1) var(--space-3);
  font: inherit;
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-xs);
}

.checkup-page__chip.is-active {
  color: var(--brand-ink);
  border-color: var(--brand-ink);
}

.checkup-page__section-title {
  margin: var(--space-4) 0 var(--space-2);
  font-size: var(--text-label);
  font-weight: 500;
}

.checkup-page__others {
  margin-top: var(--space-4);
}

.checkup-page__hint,
.checkup-page__note {
  color: var(--text-tertiary-ink);
}
</style>
