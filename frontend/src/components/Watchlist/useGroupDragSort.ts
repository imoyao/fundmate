import { ref, watch, onBeforeUnmount, type Ref } from "vue";
import Sortable from "sortablejs";
import { moveItem } from "./groupOrder";

export interface GroupDragSortOptions {
  /** 可拖拽行的容器（自定义分组列表） */
  container: Ref<HTMLElement | null | undefined>;
  /** 当前自定义分组 id 顺序（与 DOM 行同序）——用数据算新序，不从 DOM 读（见注释） */
  getIds: () => number[];
  /** 禁用态（搜索过滤中 / 落库中）：禁用时销毁 Sortable，不响应拖拽 */
  disabled: Ref<boolean>;
  /** 拖拽产生了新顺序时回调（传入完整有序 id 列表） */
  onReorder: (orderedIds: number[]) => void | Promise<unknown>;
}

/**
 * 自选分组管理弹窗的拖拽排序（sortablejs，与 `useLedgerList` 分组拖拽同范式）。
 *
 * 为什么新顺序从 `getIds()` 数据算、不从 DOM 读：
 *   onStart 会设置 draggingId 触发一次重渲染，Vue 的 patch 与 Sortable 的 DOM 移动
 *   交替发生时，从 DOM 读到的顺序不一定等于落库意图；ledger 那边同样是从数据数组 splice。
 */
export function useGroupDragSort(opts: GroupDragSortOptions) {
  const draggingId = ref<number | null>(null);
  let sortable: Sortable | null = null;

  function destroy() {
    sortable?.destroy();
    sortable = null;
  }

  function init() {
    destroy();
    const el = opts.container.value;
    if (!el || opts.disabled.value) return;
    sortable = Sortable.create(el, {
      animation: 180,
      // 整行可拖（任意位置按下即可排序）；行内操作区（编辑/删除按钮）排除在外，
      // 否则点按钮会被当成起拖，按钮点击也被吞掉。
      draggable: ".group-row--custom",
      filter: ".group-row__actions",
      // 列表限高可滚动：触屏上按住 150ms 才起拖，快速滑动仍然滚动列表
      delay: 150,
      delayOnTouchOnly: true,
      ghostClass: "group-row--ghost",
      chosenClass: "group-row--chosen",
      onStart: (evt: Sortable.SortableEvent) => {
        const id = Number((evt.item as HTMLElement).dataset.groupId);
        draggingId.value = Number.isFinite(id) ? id : null;
      },
      onEnd: (evt: Sortable.SortableEvent) => {
        draggingId.value = null;
        const { oldIndex, newIndex, from, to } = evt;
        if (oldIndex == null || newIndex == null || oldIndex === newIndex)
          return;
        // 跨容器移动不持久化（当前只有一列自定义分组；保留判断防未来多列时错写）
        if (from !== to) return;
        const ids = opts.getIds();
        const next = moveItem(ids, oldIndex, newIndex);
        if (next === ids) return;
        void opts.onReorder(next);
      }
    });
  }

  // 容器挂载（弹窗首次打开才渲染内容）与禁用态变化都要重建/销毁；
  // flush: post —— 必须等 DOM 更新完再拿 container.value。
  watch([opts.container, opts.disabled], () => init(), {
    immediate: true,
    flush: "post"
  });
  onBeforeUnmount(destroy);

  return { draggingId, init, destroy };
}
