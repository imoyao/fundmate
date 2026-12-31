// 产品详情页「持有人与利润」区块的状态与派生（2026-12-31 从
// ProductHolderProfitSection.vue 拆出——该文件越过 400 行门禁线，
// 首选抽 composable（用户纪律：别删注释凑数））。
//
// 只做状态与派生，不碰模板：取数、KPI 卡、堆叠条行、剩余事实块、
// 口径折叠区统一在这里；展示行构造在 ../components/holderProfitFacts.ts。
import { computed, ref, watch, type ComputedRef, type Ref } from "vue";
import {
  getFundEvidence,
  type FundHolderProfitResult
} from "@/api/products/fundEvidence";
import {
  feeTurnoverRows,
  holderFactRows,
  holderKpiCards,
  institutionTrendRows,
  scaleFactRows,
  type FactRow,
  type KpiCard
} from "../components/holderProfitFacts";

export interface UseHolderProfitOptions {
  symbol: Ref<string>;
}

export interface HolderProfitBlock {
  key: string;
  title: string;
  rows: FactRow[];
  note?: string;
}

/**
 * 收益口径三行与「净申赎倒轧 / 年化换手 / 合计运作费率」提为首屏 KPI 卡
 * （`holderKpiCards`），块内按 label 剔除，避免同一数字出现两次。
 * 行函数本体保持不变（holderProfitFacts.spec.ts 钉住）。
 */
const KPI_MOVED_LABELS = new Set([
  "净申赎倒轧（亿元）",
  "合计运作费率（年化）",
  "年化单边换手"
]);

export function useHolderProfit(options: UseHolderProfitOptions): {
  loading: Ref<boolean>;
  failed: Ref<boolean>;
  data: Ref<FundHolderProfitResult | null>;
  blocks: ComputedRef<HolderProfitBlock[]>;
  kpis: ComputedRef<KpiCard[]>;
  trend: ComputedRef<
    Array<{
      period: string;
      institution_ratio: number | null;
      retail_ratio: number | null;
      width: string;
    }>
  >;
  completeness: ComputedRef<
    FundHolderProfitResult["evidence_completeness"] | null
  >;
  basisNotes: ComputedRef<string[]>;
} {
  const { symbol } = options;

  const loading = ref(false);
  const data = ref<FundHolderProfitResult | null>(null);
  const failed = ref(false);

  async function load() {
    if (!symbol.value) return;
    loading.value = true;
    failed.value = false;
    try {
      const res = await getFundEvidence(symbol.value);
      data.value = res.data;
    } catch {
      data.value = null;
      failed.value = true;
    } finally {
      loading.value = false;
    }
  }

  watch(symbol, load, { immediate: true });

  const blocks = computed<HolderProfitBlock[]>(() => {
    if (!data.value) return [];
    return [
      {
        key: "holders",
        title: "持有人结构",
        rows: holderFactRows(data.value),
        note: data.value.holder_structure?.manager_holding_reason || undefined
      },
      {
        key: "scale",
        title: "规模三分解",
        rows: scaleFactRows(data.value).filter(
          row => !KPI_MOVED_LABELS.has(row.label)
        ),
        note: data.value.profit_fees?.scale_decomposition?.basis
      },
      {
        key: "fees",
        title: "费用与换手",
        rows: feeTurnoverRows(data.value).filter(
          row => !KPI_MOVED_LABELS.has(row.label)
        ),
        note: data.value.profit_fees?.trading_discipline?.basis
      }
    ].filter(block => block.rows.length > 0);
  });

  const kpis = computed(() => holderKpiCards(data.value));

  const trend = computed(() => institutionTrendRows(data.value));
  const completeness = computed(
    () => data.value?.evidence_completeness ?? null
  );

  // 各块口径长文不再内联（挤占版面），统一收进底部「口径说明」折叠区
  const basisNotes = computed(() => {
    if (!data.value) return [];
    const notes = [
      data.value.fund_return_caliber?.basis || undefined,
      ...blocks.value.map(block => block.note)
    ].filter((note): note is string => Boolean(note));
    return [...new Set(notes)];
  });

  return {
    loading,
    failed,
    data,
    blocks,
    kpis,
    trend,
    completeness,
    basisNotes
  };
}
