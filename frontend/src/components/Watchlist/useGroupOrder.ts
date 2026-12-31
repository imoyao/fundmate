import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { reorderWatchlistGroups, type WatchlistGroup } from "@/api/watchlist";
import { moveItem } from "./groupOrder";

/**
 * 自选分组顺序状态 + 落库（乐观更新、失败回滚、键盘重排播报）。
 *
 * 分工：
 * - `useGroupDragSort` 只管 sortablejs 的 DOM 拖拽与下标换算；
 * - 本 composable 管「顺序这份数据」——拖拽与键盘重排都落到 `applyOrder`，统一落库/回滚；
 * - 弹窗只做展示与关键词过滤。
 */
export function useGroupOrder(
  source: () => WatchlistGroup[],
  emitChanged: () => void
) {
  /** 自定义分组当前顺序（系统分组不参与排序，这里只存自定义） */
  const customList = ref<WatchlistGroup[]>([]);
  const saving = ref(false);
  /** 键盘重排结果播报（aria-live）：视觉上只是换位，不播报屏幕阅读器感知不到 */
  const announce = ref("");

  // props 刷新（增删改/他处变更后重拉）→ 以服务端顺序为准重排本地列表
  watch(
    source,
    list => {
      customList.value = list.filter(g => !g.is_system);
    },
    { immediate: true }
  );

  const customIds = computed(() =>
    customList.value
      .map(g => g.id)
      .filter((id): id is number => typeof id === "number")
  );

  /**
   * 应用一个新顺序并落库。
   * 先乐观生效再请求；失败回滚到改动前的顺序并提示（不静默吞掉）。
   * 入参与当前列表必须一一对应（缺项/多项/重复），否则直接拒绝，避免把分组弄丢。
   */
  async function applyOrder(orderedIds: number[]): Promise<boolean> {
    const prev = customList.value.slice();
    const byId = new Map(prev.map(g => [g.id as number, g]));
    const unique = new Set(orderedIds);
    if (
      orderedIds.length !== prev.length ||
      unique.size !== prev.length ||
      orderedIds.some(id => !byId.has(id))
    ) {
      return false;
    }
    customList.value = orderedIds.map(id => byId.get(id) as WatchlistGroup);
    saving.value = true;
    try {
      await reorderWatchlistGroups(orderedIds);
      emitChanged();
      return true;
    } catch {
      customList.value = prev;
      ElMessage.error("排序保存失败，已恢复原顺序");
      return false;
    } finally {
      saving.value = false;
    }
  }

  /** 键盘重排（拖拽的键盘等价物）：返回是否真的移动并落库成功 */
  async function moveByKeyboard(
    from: number,
    to: number,
    label: string
  ): Promise<boolean> {
    if (saving.value) return false;
    const ids = customIds.value;
    const next = moveItem(ids, from, to);
    if (next === ids) {
      // 已在首/尾：明确说「没动」，否则用户以为按键坏了。
      // 判据取收敛后的 to === 0（不是 to < from）：原地按 ↑（0→0）时 to<from 为假，会误报「最后」。
      const edge =
        Math.max(0, Math.min(ids.length - 1, to)) === 0 ? "最前" : "最后";
      announce.value = `「${label}」已在${edge}，位置未变`;
      return false;
    }
    const target = Math.max(0, Math.min(ids.length - 1, to));
    const ok = await applyOrder(next);
    if (ok)
      announce.value = `「${label}」已移到第 ${target + 1} 位（共 ${ids.length} 组）`;
    return ok;
  }

  return {
    customList,
    customIds,
    saving,
    announce,
    applyOrder,
    moveByKeyboard
  };
}
