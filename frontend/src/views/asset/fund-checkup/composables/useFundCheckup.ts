// 自选体检取数与页面状态（2026-12-17 重构）。
// 只做：拉取 + 分页/展开/筛选状态；纯函数派生在 ../checkupModel.ts。
import { computed, onMounted, ref } from "vue";
import {
  getFundCheckup,
  type FundCheckupData
} from "@/api/products/fundCheckup";
import {
  filterByLabels,
  groupItems,
  paginate,
  type CheckupGroups
} from "../checkupModel";

const PAGE_SIZE = 20;

export function useFundCheckup() {
  const data = ref<FundCheckupData | null>(null);
  const loading = ref(false);
  const failed = ref(false);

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

  const groups = computed<CheckupGroups>(() => groupItems(data.value));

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
    groups,
    abnormalRows,
    abnormalTotal: computed(() => filteredAbnormal.value.length),
    abnormalPage,
    pageSize: PAGE_SIZE,
    othersExpanded,
    othersTab,
    othersRows,
    othersTotal: computed(() => othersRowsSource.value.length),
    othersPage,
    selectedLabels,
    toggleLabel,
    switchOthersTab
  };
}
