import { computed, ref } from "vue";
import type { FundOpType, StockOpType } from "./manualEntryModel";

/**
 * 「切换操作类型」的脏检查守卫（#1891 第二步，2026-12-06 从 `index.vue` 拆出）。
 *
 * 为什么切换要问一次：各表单靠 `v-if / v-else-if` 互斥渲染，切 opType 会**直接销毁**
 * 已填的那个表单——这不是路由离开，`onBeforeRouteLeave` 拦不住。用户「点一下卖出
 * 标签想看看怎么填」就会丢掉填好的买入表单。
 *
 * 做法：opType 由 computed setter 转发，setter 里先问一次，放弃才真正写值。
 * 模板的 `v-model` 不用改，computed setter 对它是透明的。
 *
 * 原始值（`*Raw`）单独暴露：首次选定账户后的**初始化**要走 raw，不能走 computed——
 * 极端时序下（表单刚挂载就被判脏）会弹一个莫名其妙的确认框。
 */
export function useOpTypeSwitch(deps: {
  isFormDirty: () => boolean;
  /** 放弃已填内容前的确认（返回 true = 允许切换） */
  confirmDiscard: () => Promise<boolean>;
}) {
  const stockOpTypeRaw = ref<StockOpType>("buy");
  const fundOpTypeRaw = ref<FundOpType>("subscribe");

  /** 确认框在途：防止连点弹多个框，也防止两次切换交叉写值 */
  const switching = ref(false);

  async function switchOpType(next: string, apply: () => void) {
    if (switching.value) return;
    if (!deps.isFormDirty()) {
      apply();
      return;
    }
    switching.value = true;
    try {
      if (await deps.confirmDiscard()) apply();
    } finally {
      switching.value = false;
    }
  }

  const stockOpType = computed({
    get: () => stockOpTypeRaw.value,
    set: (v: StockOpType) => {
      if (v === stockOpTypeRaw.value) return;
      void switchOpType(v, () => {
        stockOpTypeRaw.value = v;
      });
    }
  });

  const fundOpType = computed({
    get: () => fundOpTypeRaw.value,
    set: (v: FundOpType) => {
      if (v === fundOpTypeRaw.value) return;
      void switchOpType(v, () => {
        fundOpTypeRaw.value = v;
      });
    }
  });

  return { stockOpType, fundOpType, stockOpTypeRaw, fundOpTypeRaw };
}
