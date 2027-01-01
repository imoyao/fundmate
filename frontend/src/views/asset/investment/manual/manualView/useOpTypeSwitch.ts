import { computed, ref } from "vue";

/**
 * 「切换操作类型」的脏检查守卫（#1891 第二步，2026-12-06 从 `index.vue` 拆出；
 * M29 起操作码改为后端目录驱动的单个 `opCode`，不再是证券 / 基金两个 ref）。
 *
 * 为什么切换要问一次：各表单靠 `v-if / v-else-if` 互斥渲染，切 opCode 会**直接销毁**
 * 已填的那个表单——这不是路由离开，`onBeforeRouteLeave` 拦不住。用户「点一下卖出
 * 标签想看看怎么填」就会丢掉填好的买入表单。
 *
 * 做法：opCode 由 computed setter 转发，setter 里先问一次，放弃才真正写值。
 * 模板的 `v-model` 不用改，computed setter 对它是透明的。
 *
 * 原始值（`*Raw`）单独暴露：账户 / 目录变化后的**纠偏回退**要走 raw，不能走 computed——
 * 那不是用户切操作，弹「放弃已填内容吗」没有意义，还会卡住自动初始化。
 */
export function useOpTypeSwitch(deps: {
  isFormDirty: () => boolean;
  /** 放弃已填内容前的确认（返回 true = 允许切换） */
  confirmDiscard: () => Promise<boolean>;
}) {
  const opCodeRaw = ref<string | null>(null);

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

  const opCode = computed<string | null>({
    get: () => opCodeRaw.value,
    set: (v: string | null) => {
      if (v == null) {
        // 程序化清空（目录没到 / 无可用操作）不弹确认
        opCodeRaw.value = null;
        return;
      }
      if (v === opCodeRaw.value) return;
      void switchOpType(v, () => {
        opCodeRaw.value = v;
      });
    }
  });

  return { opCode, opCodeRaw };
}
