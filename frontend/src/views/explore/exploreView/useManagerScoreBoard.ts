/**
 * 探市「同类百分位」榜的数据与状态（挂在黑马候选档内，2026-12-30 从优选基金池迁来）。
 *
 * 列表完全由 /api/market/manager-score-board/ 决定：后端已按当前维度排序、
 * 已过滤同类前 20% 并截断；这里只做取数、切榜与空态，**不筛选、不排序、不重算总分**。
 * 纯展示口径在 managerScoreDisplay.ts，便于脱离 Vue/router 单测。
 */
import { computed, onMounted, ref, watch } from "vue";
import {
  getManagerScoreBoard,
  type ManagerScoreBoard,
  type ManagerScoreRow
} from "@/api/managerScoreBoard";

export {
  MANAGER_SCORE_DIMENSIONS,
  boardCountText,
  formatRowScore,
  formatScorePercentile,
  managerRoute,
  medalClass,
  scoreOf,
  scoreTitle
} from "./managerScoreDisplay";

export function useManagerScoreBoard() {
  const boards = ref<ManagerScoreBoard[]>([]);
  const asOf = ref("");
  const stale = ref(false);
  const totalScored = ref(0);
  // 组件切到「同类百分位」才挂载，首帧就是「正在读取」，不闪一下空态。
  const loading = ref(true);
  const failed = ref(false);
  const emptyMessage = ref("");
  const activeKey = ref("");

  /** 选项顺序即后端 boards 顺序（overall 在前），label 取 board.title。 */
  const boardOptions = computed(() =>
    boards.value.map(board => ({
      value: board.key,
      label: board.title || board.key
    }))
  );

  watch(
    boardOptions,
    options => {
      if (!options.some(option => option.value === activeKey.value)) {
        activeKey.value = options[0]?.value ?? "";
      }
    },
    { immediate: true }
  );

  const activeBoard = computed(
    () => boards.value.find(board => board.key === activeKey.value) ?? null
  );
  const rows = computed<ManagerScoreRow[]>(
    () => activeBoard.value?.managers ?? []
  );

  async function load() {
    loading.value = true;
    failed.value = false;
    try {
      const response = await getManagerScoreBoard();
      const payload = response?.data;
      boards.value = Array.isArray(payload?.boards) ? payload.boards : [];
      asOf.value = payload?.as_of ?? "";
      stale.value = payload?.stale === true;
      totalScored.value =
        typeof payload?.total_scored === "number" &&
        Number.isFinite(payload.total_scored)
          ? payload.total_scored
          : 0;
      emptyMessage.value = payload?.empty_message || "暂无同类百分位数据";
    } catch {
      // 取数失败按失败态处理：不弹错，也不拿示例数填充；上一次的日期一并清掉。
      failed.value = true;
      boards.value = [];
      asOf.value = "";
      stale.value = false;
      totalScored.value = 0;
      emptyMessage.value = "数据暂时取不到，请稍后重试";
    } finally {
      loading.value = false;
    }
  }

  onMounted(load);

  return {
    boards,
    asOf,
    stale,
    totalScored,
    loading,
    failed,
    emptyMessage,
    activeKey,
    boardOptions,
    activeBoard,
    rows,
    load
  };
}
