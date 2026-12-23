/**
 * 上市公司财报红旗的**纯函数层**（#1946）。
 *
 * 后端把六类红旗与关键指标一次算好（`/api/stocks/financials/`），本模块只做三件事：
 * 1. **档位 → 修饰类**（与结构清单同一套 `is-alert/is-watch/is-ok/is-unknown`）；
 * 2. **数值文案**：缺数一律「—」，**绝不写 0**（「没算出来」≠「算出来是 0」）；
 * 3. **摘要**：需核查 / 留意 / 未超阈值 / 数据不足四档计数。
 *
 * 不做的事：不重算阈值、不把六项加总成一个分数（后端刻意不给总分，
 * 前端也不该自己造一个 —— 总分会被读成评级，而阈值诊断不是评级）。
 */
import type {
  FinancialFlagLevel,
  StockFinancialItem,
  StockFinancialMetric
} from "@/api/products";

export const FINANCIAL_LEVELS = ["alert", "watch", "ok", "unknown"] as const;

/** 档位 → CSS 修饰类 */
export function levelClass(level: string): string {
  return `is-${
    (FINANCIAL_LEVELS as readonly string[]).includes(level) ? level : "unknown"
  }`;
}

/** 关键指标文案：缺数「—」；百分比保留 2 位，倍数 2 位，金额折算到亿 */
export function metricText(metric: StockFinancialMetric | undefined): string {
  if (!metric || !metric.available || metric.value == null) return "—";
  const v = metric.value;
  if (metric.unit === "%") return `${v.toFixed(2)}%`;
  if (metric.unit === "倍") return `${v.toFixed(2)} 倍`;
  if (metric.unit === "元") return `${(v / 1e8).toFixed(2)} 亿`;
  return v.toFixed(2);
}

/** 摘要计数行（四档全列出，0 也显示，避免「缺一条」被读成「没查」） */
export function summarySegments(
  item: StockFinancialItem | null | undefined
): Array<{ level: FinancialFlagLevel; label: string; count: number }> {
  const counts = item?.flags?.counts;
  if (!counts) return [];
  return [
    { level: "alert", label: "需核查", count: counts.alert ?? 0 },
    { level: "watch", label: "留意", count: counts.watch ?? 0 },
    { level: "ok", label: "未超阈值", count: counts.ok ?? 0 },
    { level: "unknown", label: "数据不足", count: counts.unknown ?? 0 }
  ];
}

/** 这份红旗清单是否真的算出来了（不可用时上层显示 reason，不摆空表格） */
export function flagsUsable(
  item: StockFinancialItem | null | undefined
): boolean {
  return item?.available === true && (item.flags?.items?.length ?? 0) > 0;
}

/** 是否需要用户注意（需核查 / 留意）—— 摘要条据此选语气 */
export function needsAttention(
  item: StockFinancialItem | null | undefined
): boolean {
  const counts = item?.flags?.counts;
  if (!counts) return false;
  return (counts.alert ?? 0) + (counts.watch ?? 0) > 0;
}

/** 关键指标的展示顺序（与后端 key 对齐；缺失项按「—」渲染） */
export const METRIC_KEYS = [
  "roe",
  "revenue_yoy",
  "net_profit_yoy",
  "gross_margin",
  "nco_np",
  "free_cash_flow"
] as const;
