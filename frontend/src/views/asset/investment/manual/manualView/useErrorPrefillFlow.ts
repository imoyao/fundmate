/**
 * 错误行补录预填的页面侧编排（设计 docs/design/error-row-prefill.md）。
 *
 * 在 manual/index.vue 的 setup 里**只调一次**：读一次性快照 → provide 给
 * BuyForm/SellForm 的 composable（它们各自 inject 后回填）→ 持有提示条状态。
 *
 * 为什么用 provide/inject 而不是 props：BuyForm / SellForm 是 398/399 行的
 * 贴阈文件（>400 触发 size 门禁），加 prop 声明 + 模板绑定至少 4 行会越线；
 * 而预填是「页面级一次性事件」，不是表单的持久输入——inject 语义更贴切。
 */
import {
  computed,
  inject,
  provide,
  readonly,
  ref,
  type InjectionKey,
  type Ref
} from "vue";
import {
  ERROR_PREFILL_KEY,
  takeErrorPrefill,
  type ErrorRowPrefill
} from "@/views/asset/investment/mcp-import/components/errorPrefill";

export const ERROR_PREFILL_INJECTION: InjectionKey<
  Ref<ErrorRowPrefill | null>
> = Symbol("fm:error-prefill");

/** manual 页侧：读快照（一次性消费）+ provide 给表单 + banner 状态 */
export function useErrorPrefillFlow() {
  const data = ref<ErrorRowPrefill | null>(null);
  // sessionStorage 只在浏览器存在；SSR/测试桩缺失时 getItem 内 try-catch 降级
  if (typeof sessionStorage !== "undefined") {
    data.value = takeErrorPrefill(sessionStorage);
  }
  provide(
    ERROR_PREFILL_INJECTION,
    readonly(data) as Ref<ErrorRowPrefill | null>
  );

  const dismissed = ref(false);

  function clear(): void {
    data.value = null;
    dismissed.value = true;
    try {
      sessionStorage.removeItem(ERROR_PREFILL_KEY);
    } catch {
      /* 存储不可用：内存已清，本页不再回填 */
    }
  }

  return {
    data: readonly(data) as Ref<ErrorRowPrefill | null>,
    visible: computed(() => Boolean(data.value) && !dismissed.value),
    clear
  };
}

/** 表单 composable 侧：拿到页面提供的快照（未 provide 时返回 null，独立用表单不受影响） */
export function useInjectedErrorPrefill(): Ref<ErrorRowPrefill | null> | null {
  return inject(ERROR_PREFILL_INJECTION, null);
}
