/**
 * 重叠度分析抽屉的对决逻辑（重设计 #3702）。
 *
 * 从 FundCompareDrawer.vue 抽出：该文件加了对决式布局后破 400 行页面规模门禁，
 * 而这里全是可单测的纯派生逻辑（方向判定 / 优劣 / 条长 / 分组），
 * 放 composable 既降行数又让判据独立于渲染。
 *
 * 核心纪律：**按指标含义判优劣，不比绝对值大小**——
 * 方向来自后端权威表 `metric_directions`，波动率/溃疡指数是「越小越好」，
 * 回撤是负数（−8 优于 −25），相对差 <5% 标「接近」不硬选边。
 */
import { computed, type Ref } from "vue";
import {
  COMPARE_METRIC_ROWS,
  comparableValue,
  describeDirection,
  formatCompareMetric,
  formatComparePercentile,
  isPendingFundCell,
  judgeMetric,
  type FundCompareData
} from "./holdingOverlapModel";

type MetricRow = (typeof COMPARE_METRIC_ROWS)[number];

export interface MetricGroup {
  title: string;
  hint?: string;
  rows: MetricRow[];
}

/** 指标按含义分组，让「收益 / 风险 / 风险调整后」的对比各有落点 */
export const METRIC_GROUPS: MetricGroup[] = [
  {
    title: "收益",
    rows: COMPARE_METRIC_ROWS.filter(row =>
      ["annual_return", "ret_1m", "ret_3m", "ret_1y"].includes(row.key)
    )
  },
  {
    title: "风险",
    hint: "看方向标注",
    rows: COMPARE_METRIC_ROWS.filter(row =>
      [
        "annual_volatility",
        "max_drawdown",
        "current_drawdown",
        "ulcer_index"
      ].includes(row.key)
    )
  },
  {
    title: "风险调整后收益",
    rows: COMPARE_METRIC_ROWS.filter(row =>
      [
        "sharpe",
        "sortino",
        "calmar",
        "upi",
        "return_drawdown_ratio",
        "win_rate"
      ].includes(row.key)
    )
  }
];

export function useFundCompareDuel(
  data: Ref<FundCompareData | null>,
  /** 「准备中」列下标（#4331）：待准备整列基金的缺数格走骨架，不参与优劣判定 */
  pendingIndices?: Ref<number[]>
) {
  const pendingColumns = computed(() => pendingIndices?.value ?? []);

  const basisTone = computed(() =>
    data.value?.comparison_basis === "percentile"
      ? "fund-compare__basis--percentile"
      : ""
  );

  const caveatList = computed(() =>
    (data.value?.caveats ?? []).filter(
      text => typeof text === "string" && text.trim()
    )
  );

  const cellValue = (index: number, row: MetricRow): string => {
    const fund = data.value?.funds[index];
    if (!fund) return "—";
    if (data.value?.comparison_basis === "percentile") {
      return formatComparePercentile(fund.peer_percentiles[row.key]);
    }
    return formatCompareMetric(fund.risk?.metrics[row.key], row.percent);
  };

  /**
   * 待准备列缺数格判据（#4331）：列在 pending 中且原始值为 null。
   * 非 pending 列的 null 是「确实没有」，照常走「—」。
   */
  const cellPending = (index: number, key: string): boolean =>
    isPendingFundCell(
      index,
      comparableValue(data.value, index, key),
      pendingColumns.value
    );

  const verdictOf = (key: string) => {
    if (!data.value) return "unavailable";
    // 待准备列还在回填中：不判优劣（缺数格保持 muted），避免拿空值当结论
    if (cellPending(0, key) || cellPending(1, key)) return "unavailable";
    return judgeMetric(
      comparableValue(data.value, 0, key),
      comparableValue(data.value, 1, key),
      data.value.metric_directions?.[key]
    );
  };

  const verdictClass = (key: string, side: "a" | "b") => {
    const verdict = verdictOf(key);
    if (verdict === "unavailable") return "is-muted";
    if (verdict === "close") return "is-close";
    return verdict === side ? "is-win" : "is-lose";
  };

  const verdictLabel = (key: string) => {
    const verdict = verdictOf(key);
    if (verdict === "close") return "接近";
    if (verdict === "unavailable") return "—";
    return "";
  };

  const direction = (key: string) =>
    describeDirection(data.value?.metric_directions?.[key]);

  /**
   * 条长表示相对优度，而非原始数值——否则波动率 22.94% 的条会比 6.44% 长，
   * 与「越小越好」的结论相反。优侧恒满，劣侧按相对差缩短（下限 30%，留可见宽度）。
   */
  const barWidth = (key: string, side: "a" | "b"): string => {
    const valA = data.value ? comparableValue(data.value, 0, key) : null;
    const valB = data.value ? comparableValue(data.value, 1, key) : null;
    if (
      valA == null ||
      valB == null ||
      Number.isNaN(valA) ||
      Number.isNaN(valB)
    ) {
      return "0%";
    }
    const verdict = verdictOf(key);
    if (verdict === "close") return "100%";
    const scale = Math.max(Math.abs(valA), Math.abs(valB));
    if (scale === 0) return "100%";
    const sideVal = side === "a" ? valA : valB;
    const otherVal = side === "a" ? valB : valA;
    const ratio = 1 - Math.abs(sideVal - otherVal) / scale;
    return sideVal === otherVal
      ? "100%"
      : `${Math.round(Math.max(0.3, ratio) * 100)}%`;
  };

  const barClass = (key: string, side: "a" | "b") => verdictClass(key, side);

  return {
    METRIC_GROUPS,
    basisTone,
    caveatList,
    cellPending,
    cellValue,
    direction,
    verdictClass,
    verdictLabel,
    barWidth,
    barClass
  };
}
