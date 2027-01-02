import { ref } from "vue";
import { describe, expect, it } from "vitest";
import {
  COMPARE_METRIC_ROWS,
  isPendingFundCell,
  pendingFundIndices,
  type FundCompareData
} from "../holdingOverlapModel";
import { useFundCompareDuel } from "../useFundCompareDuel";

/**
 * 基金对比抽屉「准备中」的纯判据（#4331）。
 *
 * 后端 pending 粒度是**整只基金**（`metrics_pending` 只有基金代码，没有 columns
 * 数组），所以这里钉住三件事：
 * 1. 按 `funds[i].fund_code` 匹配出待准备列下标（0 / 1）；
 * 2. 只有「pending 列 + 原始值为 null」才算待准备格，非 pending 列的 null 仍走「—」；
 * 3. 待准备缺数格不显示误导性的优劣判定（muted / 0% / unavailable）。
 */
const compareData = (over: Partial<FundCompareData> = {}): FundCompareData => ({
  scope: "家庭",
  fund_type_ids: [7, 7],
  same_type: true,
  comparison_basis: "absolute",
  metric_directions: {
    annual_return: true,
    annual_volatility: false,
    sharpe: true
  },
  funds: [
    {
      fund_code: "000001",
      risk: {
        as_of: "2026-06-30",
        fund_type_id: 7,
        window_label: "近3年",
        sample_points: 100,
        basis: "acc_nav",
        metrics: {
          annual_return: -3.86,
          annual_volatility: 22.94,
          sharpe: -0.87
        }
      },
      peer_percentiles: {},
      xirr: { xirr: null, xirr_reason: "no_cashflow", cashflow_count: 0 }
    },
    {
      fund_code: "000002",
      risk: null,
      peer_percentiles: {},
      xirr: { xirr: null, xirr_reason: "no_cashflow", cashflow_count: 0 }
    }
  ],
  caveats: [],
  xirr_note: "",
  ...over
});

const rowOf = (key: string) =>
  COMPARE_METRIC_ROWS.find(row => row.key === key)!;

describe("基金对比「准备中」纯判据（#4331）", () => {
  it("pendingFundIndices：按 fund_code 匹配出待准备列下标（整只基金粒度）", () => {
    const funds = compareData().funds;
    expect(pendingFundIndices(funds, [])).toEqual([]);
    expect(pendingFundIndices(funds, ["000002"])).toEqual([1]);
    expect(pendingFundIndices(funds, ["000001"])).toEqual([0]);
    expect(pendingFundIndices(funds, ["000001", "000002"])).toEqual([0, 1]);
    // 不在本次对比里的代码不占列
    expect(pendingFundIndices(funds, ["999999"])).toEqual([]);
  });

  it("isPendingFundCell：只有 pending 列 + null 才算待准备格，非 pending 的 null 照常「—」", () => {
    expect(isPendingFundCell(1, null, [1])).toBe(true);
    expect(isPendingFundCell(1, undefined, [1])).toBe(true);
    expect(isPendingFundCell(1, -3.86, [1])).toBe(false); // 已有值不遮
    expect(isPendingFundCell(1, null, [])).toBe(false); // 非 pending 的 null = 确实没有
    expect(isPendingFundCell(0, null, [1])).toBe(false); // 另一列不受影响
  });

  it("待准备缺数格：cellPending 命中、判定保持 unavailable（muted / 0%），不拿空值当结论", () => {
    const data = ref<FundCompareData | null>(compareData());
    const pendingIndices = ref([1]);
    const duel = useFundCompareDuel(data, pendingIndices);
    const row = rowOf("annual_return");

    expect(duel.cellPending(1, row.key)).toBe(true);
    expect(duel.cellPending(0, row.key)).toBe(false);
    // 非 pending 列照常出值 / 判定
    expect(duel.cellValue(0, row)).toBe("-3.86%");
    expect(duel.verdictClass(row.key, "a")).toBe("is-muted");
    expect(duel.verdictClass(row.key, "b")).toBe("is-muted");
    expect(duel.verdictLabel(row.key)).toBe("—");
    expect(duel.barWidth(row.key, "a")).toBe("0%");
    expect(duel.barWidth(row.key, "b")).toBe("0%");
    // 缺数兜底仍是「—」（非 pending 路径不变）
    expect(duel.cellValue(1, row)).toBe("—");
  });

  it("非 pending 的 null 不是待准备格：仍按 unavailable / 「—」处理", () => {
    const data = ref<FundCompareData | null>(compareData());
    const duel = useFundCompareDuel(data, ref([]));
    const row = rowOf("annual_return");

    expect(duel.cellPending(1, row.key)).toBe(false);
    expect(duel.cellValue(1, row)).toBe("—");
    expect(duel.verdictClass(row.key, "a")).toBe("is-muted");
    expect(duel.verdictLabel(row.key)).toBe("—");
  });

  it("pending 列已有值时照常比较（判定不因 pending 标记被误压成 unavailable）", () => {
    const base = compareData();
    const withB = compareData({
      funds: [
        base.funds[0],
        {
          ...base.funds[1],
          risk: {
            as_of: "2026-06-30",
            fund_type_id: 7,
            window_label: "近3年",
            sample_points: 100,
            basis: "acc_nav",
            metrics: {
              annual_return: -18.46,
              annual_volatility: 6.44,
              sharpe: -0.83
            }
          }
        }
      ]
    });
    const duel = useFundCompareDuel(ref(withB), ref([1]));
    const row = rowOf("annual_return");

    expect(duel.cellPending(1, row.key)).toBe(false);
    expect(duel.verdictClass(row.key, "a")).toBe("is-win");
    expect(duel.verdictClass(row.key, "b")).toBe("is-lose");
  });
});
