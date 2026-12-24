// 自选体检取数与页面状态（2026-12-18 重构：持仓状态筛选 + 标签筛选）。
// 只做：拉取 + 分页/展开/筛选状态；纯函数派生在 ../checkupModel.ts。
import { computed, onMounted, ref } from "vue";
import {
  getFundCheckup,
  type FundCheckupData
} from "@/api/products/fundCheckup";
import {
  collectLabelOptions,
  countBySource,
  filterByLabels,
  filterBySource,
  groupCheckupItems,
  paginate,
  type CheckupGroups,
  type CheckupSourceFilter
} from "../checkupModel";

const PAGE_SIZE = 20;

export function useFundCheckup() {
  const data = ref<FundCheckupData | null>(null);
  const loading = ref(false);
  const failed = ref(false);

  const sourceFilter = ref<CheckupSourceFilter>("all");
  const abnormalPage = ref(1);
  // el-collapse 的 v-model 是展开项 key 数组，不是 boolean
  const othersExpanded = ref<string[]>([]);
  const othersTab = ref<"normal" | "missing">("missing");
  const othersPage = ref(1);
  const selectedLabels = ref<string[]>([]);

  async function load() {
    loading.value = true;
    failed.value = false;
    try {
      const response = await getFundCheckup();
      data.value = response?.data ?? null;
      // 筛选或换页后条数变化，防止当前页越界成空白页
      abnormalPage.value = 1;
      othersPage.value = 1;
    } catch {
      failed.value = true;
    } finally {
      loading.value = false;
    }
  }

  const allItems = computed(() => data.value?.items ?? []);
  const sourceCounts = computed(() => countBySource(allItems.value));
  const groups = computed<CheckupGroups>(() =>
    groupCheckupItems(filterBySource(allItems.value, sourceFilter.value))
  );
  const labelOptions = computed(() =>
    collectLabelOptions(groups.value.abnormal)
  );

  const filteredAbnormal = computed(() =>
    filterByLabels(groups.value.abnormal, selectedLabels.value)
  );
  const abnormalRows = computed(() =>
    paginate(filteredAbnormal.value, abnormalPage.value, PAGE_SIZE)
  );

  const othersRowsSource = computed(() =>
    othersTab.value === "missing" ? groups.value.missing : groups.value.normal
  );
  const othersRows = computed(() =>
    paginate(othersRowsSource.value, othersPage.value, PAGE_SIZE)
  );

  function setSourceFilter(next: CheckupSourceFilter) {
    if (sourceFilter.value === next) return;
    sourceFilter.value = next;
    // 标签选项随持仓范围变化，切换后清掉旧选择避免出现空集筛选
    selectedLabels.value = [];
    abnormalPage.value = 1;
    othersPage.value = 1;
  }

  function toggleLabel(label: string) {
    const idx = selectedLabels.value.indexOf(label);
    if (idx >= 0) selectedLabels.value.splice(idx, 1);
    else selectedLabels.value.push(label);
    abnormalPage.value = 1;
  }

  function switchOthersTab(tab: "normal" | "missing") {
    othersTab.value = tab;
    othersPage.value = 1;
  }

  onMounted(() => void load());

  return {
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
    abnormalTotal: computed(() => filteredAbnormal.value.length),
    abnormalPage,
    pageSize: PAGE_SIZE,
    othersExpanded,
    othersTab,
    othersRows,
    othersTotal: computed(() => othersRowsSource.value.length),
    othersPage,
    switchOthersTab
  };
}
