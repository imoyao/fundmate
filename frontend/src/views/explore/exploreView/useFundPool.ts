/**
 * 基金池优选档的取数与列配置。
 *
 * 榜单字段口径完全由上游 /api/market/fund-pool/ 决定：同名 yield_value 在收益榜、
 * 新高榜、情绪榜含义不同，所以列配置与格式化绑在榜单 key 上，不在这里统一解读。
 */
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  getFundPool,
  type FundPoolBoard,
  type FundPoolRow
} from "@/api/fundPool";
import { bareFundCode } from "./fundCode";

export { bareFundCode } from "./fundCode";

/** 琅琊是跨榜交叉榜，后端给了才出现；其余为主力策略榜。 */
const PREFERRED_BOARDS = [
  { value: "langya", label: "基金琅琊" },
  { value: "excess", label: "稳健超额" },
  { value: "upi", label: "UPI" },
  { value: "rolling_upi", label: "滚动UPI" },
  { value: "stepwise_rising", label: "步步高升" },
  { value: "newhigh", label: "持续新高" }
] as const;

export interface FundColumn {
  field: string;
  label: string;
  kind: "percent" | "integer" | "number" | "tags";
  left?: boolean;
}

/** 收益列才乘 100 走百分比格式；数值列直出，避免把新天数 / 情绪值读成收益率。 */
const BOARD_COLUMNS: Record<string, FundColumn[]> = {
  langya: [
    { field: "count", label: "上榜次数", kind: "integer" },
    { field: "ranking_names", label: "上榜榜单", kind: "tags", left: true }
  ],
  excess: [
    { field: "super_yield_1y", label: "近1年超额", kind: "percent" },
    { field: "super_yield_1m", label: "近1月超额", kind: "percent" }
  ],
  upi: [
    { field: "yield_value", label: "收益", kind: "percent" },
    { field: "upi", label: "UPI", kind: "number" }
  ],
  rolling_upi: [
    { field: "yield_value", label: "收益", kind: "percent" },
    { field: "upi", label: "UPI", kind: "number" }
  ],
  stepwise_rising: [
    { field: "yield_3", label: "近3年", kind: "percent" },
    { field: "ytd", label: "今年以来", kind: "percent" }
  ],
  newhigh: [{ field: "yield_value", label: "新高天数", kind: "integer" }],
  sentiment: [{ field: "yield_value", label: "情绪值", kind: "number" }]
};

/** 未配置的榜：按字段存在性取前两列，不显示空列。 */
const GENERIC_COLUMNS: FundColumn[] = [
  { field: "count", label: "上榜次数", kind: "integer" },
  { field: "ranking_names", label: "上榜榜单", kind: "tags", left: true },
  { field: "yield_value", label: "数值", kind: "number" },
  { field: "yield_3", label: "近3年", kind: "number" },
  { field: "ytd", label: "今年以来", kind: "number" },
  { field: "upi", label: "UPI", kind: "number" },
  { field: "super_yield_1y", label: "近1年超额", kind: "number" },
  { field: "super_yield_1m", label: "近1月超额", kind: "number" }
];

const hasValue = (row: FundPoolRow, field: string) => {
  const value: unknown = row[field];
  if (value === null || value === undefined || value === "") return false;
  if (Array.isArray(value)) return value.length > 0;
  return true;
};

export function useFundPool() {
  const router = useRouter();
  const boards = ref<FundPoolBoard[]>([]);
  const asOf = ref("");
  const stale = ref(false);
  const loading = ref(false);
  const failed = ref(false);
  const activeKey = ref("");

  const boardOptions = computed<Array<{ value: string; label: string }>>(() => {
    const available = PREFERRED_BOARDS.filter(opt =>
      boards.value.some(board => board.key === opt.value)
    );
    if (available.length) {
      return available.map(opt => ({ value: opt.value, label: opt.label }));
    }
    // 上游给了约定外的榜也要能看，不让整档变空。
    return boards.value.map(board => ({
      value: board.key,
      label: board.title || board.key
    }));
  });

  watch(
    boardOptions,
    options => {
      if (!options.some(opt => opt.value === activeKey.value)) {
        activeKey.value = options[0]?.value ?? "";
      }
    },
    { immediate: true }
  );

  const activeBoard = computed(
    () => boards.value.find(board => board.key === activeKey.value) ?? null
  );
  const rows = computed<FundPoolRow[]>(() => activeBoard.value?.funds ?? []);

  const columns = computed(() => {
    const configured = BOARD_COLUMNS[activeKey.value] ?? GENERIC_COLUMNS;
    return configured
      .filter(column => rows.value.some(row => hasValue(row, column.field)))
      .slice(0, 2);
  });

  async function load() {
    loading.value = true;
    failed.value = false;
    try {
      const response = await getFundPool();
      const payload = response?.data;
      boards.value = Array.isArray(payload?.boards) ? payload.boards : [];
      asOf.value = payload?.as_of ?? "";
      stale.value = payload?.stale === true;
    } catch {
      // 取数失败按空态处理：不弹错，也不拿示例数填充。
      failed.value = true;
      boards.value = [];
    } finally {
      loading.value = false;
    }
  }

  onMounted(load);

  const openFund = (code?: string) => {
    const bare = bareFundCode(code);
    if (!bare) return;
    void router.push(`/fund/${bare}`);
  };

  return {
    boards,
    asOf,
    stale,
    loading,
    failed,
    activeKey,
    boardOptions,
    activeBoard,
    rows,
    columns,
    load,
    openFund
  };
}

/** 收益列：上游小数 ×100；正号跟随数字同色。 */
export function cellText(row: FundPoolRow, column: FundColumn): string {
  const value: unknown = row[column.field];
  if (typeof value === "number" && Number.isFinite(value)) {
    if (column.kind === "percent") {
      return `${value > 0 ? "+" : ""}${(value * 100).toFixed(1)}%`;
    }
    if (column.kind === "integer") return String(Math.round(value));
    return String(value);
  }
  return value === null || value === undefined || value === ""
    ? "—"
    : String(value);
}

export function cellClass(row: FundPoolRow, column: FundColumn) {
  if (column.kind !== "percent") return "fp-cell--neutral";
  const value = row[column.field];
  if (typeof value !== "number" || value === 0) return "fp-cell--neutral";
  return value > 0 ? "fp-cell--up" : "fp-cell--down";
}

export function tagList(row: FundPoolRow, field: string): string[] {
  const value: unknown = row[field];
  return Array.isArray(value) ? value.map(String) : [];
}

export function rankText(row: FundPoolRow) {
  const rank = row.rank_display ?? row.rank;
  return rank === null || rank === undefined ? "—" : String(rank);
}

export function medalClass(row: FundPoolRow) {
  const rank = Number(row.rank);
  if (!Number.isInteger(rank) || rank < 1 || rank > 3) return "";
  return ["", "fp-medal--gold", "fp-medal--silver", "fp-medal--bronze"][rank];
}
