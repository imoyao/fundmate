import { computed, onMounted, ref, watch } from "vue";
import { getCashFlow, type CashFlow } from "@/api/summary";
import { errorMessageOf } from "@/utils/errorMessage";
import { formatAmount } from "@/utils/currency";
import {
  cashFlowParams,
  type CashFlowRange,
  type CashFlowScope
} from "./cashFlowParams";

/**
 * 资金流动的取数与区间状态（从 `index.vue` 抽出）。
 *
 * 抽出的直接理由：`index.vue` 已贴近 vue-size 的 400 行阈值，
 * 把取数收敛到 composable 后主文件净减。
 * 另一层理由：区间枚举与请求参数以前埋在组件里，全周期口径无法单测，
 * 现在收敛到无依赖的 `cashFlowParams.ts` 纯函数并配单测。
 *
 * 档位表本身在 `utils/chartRange.ts`（#3107 与超额走势 / 收益归因共用）；
 * `inception` 由后端按作用域解析最早资金流水，前端无需先取 first_txn_date
 * 再发第二次请求（冷启动鸡生蛋）。
 */
export type { CashFlowScope };

export function useCashFlow(scope: CashFlowScope) {
  /** 默认近1年：与改造前的 365 天等价，切档带来的口径变化不该由默认值承担 */
  const range = ref<CashFlowRange>("1y");
  const data = ref<CashFlow | null>(null);
  const loadError = ref("");
  /**
   * 取数中。**必须显式暴露**：没有它，面板在数据回来前会渲染成「四格全 — +
   * 两块空画布」，与「这个账户确实没有资金流动数据」完全同形（实测账户 id=12
   * 首屏就是这样，而接口其实返回了 366 个净值点）。
   */
  const loading = ref(false);

  const totals = computed(() => data.value?.totals ?? null);
  const missingDays = computed(
    () => data.value?.coverage?.missing_nav_days ?? 0
  );
  /** 全周期起点标签：无论当前切到哪档都回带，让用户知道「投资以来」从哪天算 */
  const inceptionLabel = computed(() => data.value?.first_txn_date ?? null);

  /**
   * 「真·空」：有响应、但净值序列与月度柱都为空。
   *
   * 与 `loading` 分开判——加载中两侧同样为空，混在一起就会出现「数据还在路上，
   * 页面先告诉你没有数据」。空态不画图、也不堆四个 `—`：那是把「没有」
   * 写成「有，但不知道多少」。
   */
  const isEmpty = computed(() => {
    if (!data.value) return false;
    return (
      (data.value.net_worth_series?.length ?? 0) === 0 &&
      (data.value.monthly?.length ?? 0) === 0
    );
  });

  /** 空态文案按作用域换主语（账户 / 组合 / 家庭），与面板标题同级词汇 */
  const emptyText = computed(() =>
    scope.family
      ? "本家庭还没有可画的资金流动数据：没有任何入金 / 出金记录。"
      : "本账户还没有可画的资金流动数据：既没有入金 / 出金记录，也没有净值序列。"
  );

  function money(value?: number | null): string {
    if (value === null || value === undefined) return "—";
    return `¥${formatAmount(value)}`;
  }

  async function fetchCashFlow() {
    // 三级作用域：家庭级没有 id，故「三样都没有」才算没指定作用域
    if (!scope.family && scope.ledgerId == null && scope.portfolioId == null)
      return;
    const params = cashFlowParams(range.value, scope);
    loadError.value = "";
    loading.value = true;
    try {
      const res = await getCashFlow(params);
      data.value = res.data;
    } catch (e) {
      // 端点 400 或网络错误：如实报，不留旧图（旧图 = 假数据）
      data.value = null;
      loadError.value = errorMessageOf(e) || "资金流动数据加载失败";
      console.error("获取资金流动失败:", e);
    } finally {
      loading.value = false;
    }
  }

  onMounted(fetchCashFlow);
  watch(
    () => [scope.family, scope.ledgerId, scope.portfolioId, range.value],
    fetchCashFlow
  );

  return {
    range,
    data,
    loading,
    loadError,
    totals,
    missingDays,
    inceptionLabel,
    isEmpty,
    emptyText,
    money,
    refresh: fetchCashFlow
  };
}
