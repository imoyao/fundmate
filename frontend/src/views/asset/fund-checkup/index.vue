<!--
  自选体检 · 深度页面（2026-12-18 重构）
  默认只列需要关注的基金，其余（正常 / 数据不足）折叠。
  只陈述可核对事实，不给出买卖建议。数据全来自本地快照，请求路径零外部调用。
-->
<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import MetricGrid from "@/components/MetricGrid/index.vue";
import MetricCard from "@/components/MetricCard/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { productRoute } from "@/utils/productIdentity";
import CheckupFilterBar from "./components/CheckupFilterBar.vue";
import CheckupTable from "./components/CheckupTable.vue";
import { useFundCheckup } from "./composables/useFundCheckup";

defineOptions({ name: "AssetFundCheckup" });

const router = useRouter();
const {
  data,
  loading,
  failed,
  load,
  sourceFilter,
  sourceCounts,
  setSourceFilter,
  groups,
  labelOptions,
  selectedLabels,
  toggleLabel,
  abnormalRows,
  abnormalTotal,
  abnormalPage,
  pageSize,
  othersExpanded,
  othersTab,
  othersRows,
  othersTotal,
  othersPage,
  switchOthersTab
} = useFundCheckup();

const othersTabOptions = computed(() => [
  {
    label: "数据不足",
    value: "missing" as const,
    count: groups.value.missing.length
  },
  {
    label: "正常",
    value: "normal" as const,
    count: groups.value.normal.length
  }
]);

const othersCount = computed(
  () => groups.value.normal.length + groups.value.missing.length
);

const asOfLabel = computed(() =>
  data.value?.as_of ? `截至 ${data.value.as_of}` : ""
);

const abnormalEmptyText = computed(() => {
  if (selectedLabels.value.length) return "当前标签筛选下没有需要关注的基金。";
  if (sourceFilter.value !== "all") return "当前持仓范围下没有需要关注的基金。";
  return "本次体检没有需要关注的基金。";
});

function goDetail(code: string) {
  const path = productRoute({ assetType: "fund", symbol: code });
  if (path) void router.push(path);
}
</script>

<template>
  <div class="checkup-page min-h-full">
    <PageHeaderBar
      title="自选体检"
      subtitle="基于你的持仓与自选，列出可核对的风险指标事实，不构成买卖建议"
      :updated-at="asOfLabel"
    />

    <div class="checkup-page__shell">
      <PageSkeleton v-if="loading && !data" :cards="4" :table-rows="6" />

      <template v-else-if="failed">
        <CardBlock>
          <p class="checkup-page__hint">体检数据暂时取不到，请稍后重试。</p>
          <el-button @click="load">重试</el-button>
        </CardBlock>
      </template>

      <template v-else-if="data">
        <MetricGrid>
          <MetricCard
            title="已体检"
            :value="data.coverage.requested"
            unit="只"
          />
          <MetricCard
            title="需要关注"
            :value="data.coverage.abnormal"
            unit="只"
          />
          <MetricCard
            title="指标齐全"
            :value="data.coverage.with_metrics"
            unit="只"
          />
          <MetricCard
            title="数据不足"
            :value="data.coverage.missing"
            unit="只"
          />
        </MetricGrid>

        <CardBlock>
          <CheckupFilterBar
            :source="sourceFilter"
            :source-counts="sourceCounts"
            :label-options="labelOptions"
            :selected-labels="selectedLabels"
            @change-source="setSourceFilter"
            @toggle-label="toggleLabel"
          />

          <SectionHeader
            class="checkup-page__section"
            :title="`需要关注（${abnormalTotal}）`"
          />
          <p v-if="!abnormalRows.length" class="checkup-page__hint">
            {{ abnormalEmptyText }}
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
                其余 {{ othersCount }} 只（正常 / 数据不足）
              </template>
              <SegmentedControl
                :model-value="othersTab"
                :options="othersTabOptions"
                size="small"
                aria-label="其余基金分组"
                class="checkup-page__others-tabs"
                @change="switchOthersTab"
              />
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
        </CardBlock>

        <ul v-if="data.caveats.length" class="checkup-page__caveats">
          <li v-for="note in data.caveats" :key="note">{{ note }}</li>
        </ul>
      </template>
    </div>
  </div>
</template>

<style scoped>
.checkup-page__shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-standard);
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: 0 auto;
}

.checkup-page__section {
  margin-top: var(--space-standard);
}

.checkup-page__others {
  margin-top: var(--space-standard);
}

.checkup-page__others-tabs {
  margin-bottom: var(--space-3);
}

.checkup-page__hint {
  color: var(--text-tertiary-ink);
}

.checkup-page__caveats {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  list-style: none;
}
</style>
