import { beforeEach, describe, expect, it, vi } from "vitest";
import { ref } from "vue";
import type { DiagnosisData } from "@/api/strategyEngine";
import type { DiagnosisFocus } from "../components/diagnosisModel";

/**
 * `useStrategyConfig` 的筛选态与请求竞态（设计 §2.4 / §7.1，PRD 6.2 / 6.3）。
 *
 * 这里钉住四条「写错不报错」的口径：
 * 1. 首屏只有**一次**诊断请求（默认全选 = 不传 `strategy`），程序回填全选不发请求；
 * 2. 快速连点时只采纳**最后一次**响应（旧响应后到不得覆盖新结果）；
 * 3. 用户清空勾选**不发请求**（后端会把空数组翻成「全量」，语义正好相反），
 *    视图走「筛选后无匹配」；
 * 4. 「立即检查提醒」的两种提示文案要区分配比与状态变化两个分项。
 */

const mocks = vi.hoisted(() => ({
  getEngineDiagnosis: vi.fn(),
  getEngineStrategies: vi.fn(),
  getEngineBehavior: vi.fn(),
  refreshStrategyReminders: vi.fn(),
  getAllocation: vi.fn(),
  saveAllocation: vi.fn(),
  messageSuccess: vi.fn(),
  messageInfo: vi.fn()
}));

vi.mock("@/api/strategyEngine", () => ({
  getEngineDiagnosis: mocks.getEngineDiagnosis,
  getEngineStrategies: mocks.getEngineStrategies,
  getEngineBehavior: mocks.getEngineBehavior,
  refreshStrategyReminders: mocks.refreshStrategyReminders,
  getAllocation: mocks.getAllocation,
  saveAllocation: mocks.saveAllocation
}));

vi.mock("element-plus", () => ({
  ElMessage: { success: mocks.messageSuccess, info: mocks.messageInfo }
}));

import {
  useAllocationTargets,
  useStrategyDiagnosis
} from "../useStrategyConfig";

const STRATEGIES = [
  { code: "trend_following", name: "趋势跟踪" },
  { code: "swing", name: "波段交易" }
];

/** 一个可按需 resolve 的 promise：用来精确制造「响应乱序到达」 */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function diagnosisOf(familyId: number): {
  data: DiagnosisData;
  message: string;
} {
  return {
    data: {
      family_id: familyId,
      holding_count: 1,
      items: [
        {
          symbol: "000001",
          name: "华夏成长",
          asset_type: "fund",
          sample_size: 260,
          as_of: "2026-11-28",
          data_sufficient: true,
          signals: [
            {
              strategy_code: "trend_following",
              symbol: "000001",
              action: "reduce",
              state: "reducing",
              reason: "净值跌破快线",
              metrics: {},
              as_of: "2026-11-28",
              state_since: "2026-11-28"
            }
          ]
        }
      ]
    },
    message: "ok"
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getEngineStrategies.mockResolvedValue({
    data: STRATEGIES,
    message: "ok"
  });
  mocks.getEngineBehavior.mockResolvedValue({
    data: { family_id: 1, profiles: [], summary: { symbol_count: 0 } },
    message: "ok"
  });
  mocks.getEngineDiagnosis.mockResolvedValue(diagnosisOf(1));
});

describe("首屏：一次请求 + 程序回填不发请求（PRD 6.2）", () => {
  it("loadDiagnosis 只打一次诊断，且不传 strategy", async () => {
    const { loadDiagnosis, diagnosis, selectedStrategyCodes } =
      useStrategyDiagnosis();
    await loadDiagnosis();

    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(1);
    // 默认全选 ⇒ **不带** strategy 参数（传了就等于把「当前可运行」冻在前端）
    const [firstArg] = mocks.getEngineDiagnosis.mock.calls[0];
    expect(firstArg).toBeUndefined();
    expect(diagnosis.value?.family_id).toBe(1);
    // 回填「全选」——只为让选择器显示成已选中
    expect(selectedStrategyCodes.value).toEqual(["trend_following", "swing"]);
  });

  it("syncSelection（程序回填）不触发任何请求", async () => {
    const { loadDiagnosis, syncSelection } = useStrategyDiagnosis();
    await loadDiagnosis();
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(1);

    syncSelection(["trend_following"]);
    syncSelection(["trend_following", "swing"]);
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(1);
  });
});

describe("请求竞态：只采纳最后一次（PRD 6.3 / 验收 12）", () => {
  it("连点 3 次，旧响应后到也不得覆盖新结果", async () => {
    const { loadDiagnosis, onStrategyChange, diagnosis } =
      useStrategyDiagnosis();
    await loadDiagnosis();

    const first = deferred<ReturnType<typeof diagnosisOf>>();
    const second = deferred<ReturnType<typeof diagnosisOf>>();
    const third = deferred<ReturnType<typeof diagnosisOf>>();
    mocks.getEngineDiagnosis
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
      .mockReturnValueOnce(third.promise);

    const p1 = onStrategyChange(["trend_following"]);
    const p2 = onStrategyChange(["swing"]);
    const p3 = onStrategyChange(["trend_following", "swing"]);

    // 故意乱序：最后一次先回，最早的响应最后回
    third.resolve(diagnosisOf(3));
    await p3;
    second.resolve(diagnosisOf(2));
    await p2;
    first.resolve(diagnosisOf(1));
    await p1;

    expect(diagnosis.value?.family_id).toBe(3);
  });

  it("旧响应不得关掉新请求的 loading", async () => {
    const { loadDiagnosis, onStrategyChange, diagnosisLoading } =
      useStrategyDiagnosis();
    await loadDiagnosis();

    const older = deferred<ReturnType<typeof diagnosisOf>>();
    const newer = deferred<ReturnType<typeof diagnosisOf>>();
    mocks.getEngineDiagnosis
      .mockReturnValueOnce(older.promise)
      .mockReturnValueOnce(newer.promise);

    const p1 = onStrategyChange(["trend_following"]);
    const p2 = onStrategyChange(["swing"]);

    older.resolve(diagnosisOf(1));
    await p1;
    expect(diagnosisLoading.value, "新请求还在飞，不能被旧响应关掉").toBe(true);

    newer.resolve(diagnosisOf(2));
    await p2;
    expect(diagnosisLoading.value).toBe(false);
  });

  it("失败态只由最后一次请求决定", async () => {
    const { loadDiagnosis, onStrategyChange, diagnosisError } =
      useStrategyDiagnosis();
    await loadDiagnosis();

    const older = deferred<ReturnType<typeof diagnosisOf>>();
    const newer = deferred<ReturnType<typeof diagnosisOf>>();
    mocks.getEngineDiagnosis
      .mockReturnValueOnce(older.promise)
      .mockReturnValueOnce(newer.promise);

    const p1 = onStrategyChange(["trend_following"]);
    const p2 = onStrategyChange(["swing"]);
    newer.resolve(diagnosisOf(2));
    await p2;
    older.reject(new Error("旧请求失败"));
    await p1;

    expect(diagnosisError.value, "旧请求的失败不得污染当前状态").toBe(false);
  });
});

describe("行为画像失败：局部降级，不拖垮诊断信号（2026-12-10）", () => {
  it("行为接口超时时诊断信号照常可见，且 diagnosisError 为 false", async () => {
    mocks.getEngineBehavior.mockRejectedValueOnce(
      new Error("timeout of 10000ms exceeded")
    );
    const {
      loadDiagnosis,
      diagnosis,
      diagnosisError,
      behaviorError,
      visibleItems
    } = useStrategyDiagnosis();
    await loadDiagnosis();

    expect(diagnosisError.value).toBe(false);
    expect(behaviorError.value).toBe(true);
    expect(diagnosis.value?.items).toHaveLength(1);
    expect(visibleItems.value).toHaveLength(1);
  });

  it("诊断接口自身失败时仍进入失败态", async () => {
    mocks.getEngineDiagnosis.mockRejectedValueOnce(new Error("500"));
    const { loadDiagnosis, diagnosisError, behaviorError } =
      useStrategyDiagnosis();
    await loadDiagnosis();

    expect(diagnosisError.value).toBe(true);
    expect(behaviorError.value).toBe(false);
  });
});

describe("用户清空勾选：不发请求 + 视图为空（设计 §2.4 最容易写错处）", () => {
  it("清空勾选不请求，visibleItems 为空", async () => {
    const { loadDiagnosis, onStrategyChange, visibleItems, selectionEmpty } =
      useStrategyDiagnosis();
    await loadDiagnosis();
    expect(visibleItems.value).toHaveLength(1);

    await onStrategyChange([]);

    expect(
      mocks.getEngineDiagnosis,
      "清空勾选不得发请求"
    ).toHaveBeenCalledTimes(1);
    expect(selectionEmpty.value).toBe(true);
    expect(visibleItems.value).toEqual([]);
  });

  it("重新勾上后恢复请求与列表", async () => {
    const { loadDiagnosis, onStrategyChange, visibleItems, selectionEmpty } =
      useStrategyDiagnosis();
    await loadDiagnosis();
    await onStrategyChange([]);
    expect(visibleItems.value).toEqual([]);

    await onStrategyChange(["trend_following"]);
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(2);
    expect(mocks.getEngineDiagnosis).toHaveBeenLastCalledWith([
      "trend_following"
    ]);
    expect(selectionEmpty.value).toBe(false);
    expect(visibleItems.value).toHaveLength(1);
  });
});

describe("状态档：纯本地过滤，不发请求（PRD 6.3）", () => {
  it("切到「只看需关注」不请求，且只留 reduce / sell", async () => {
    const { loadDiagnosis, onStatusChange, visibleItems } =
      useStrategyDiagnosis();
    await loadDiagnosis();
    const before = mocks.getEngineDiagnosis.mock.calls.length;

    onStatusChange("alerting");
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(before);
    expect(visibleItems.value).toHaveLength(1);
    expect(visibleItems.value[0].signals[0].action).toBe("reduce");
  });
});

describe("重置筛选（P1-3）", () => {
  it("从部分勾选恢复全选，并重新拉一次全量", async () => {
    const {
      loadDiagnosis,
      onStrategyChange,
      resetFilters,
      selectedStrategyCodes
    } = useStrategyDiagnosis();
    await loadDiagnosis();
    await onStrategyChange(["swing"]);
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(2);

    resetFilters();
    expect(selectedStrategyCodes.value).toEqual(["trend_following", "swing"]);
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(3);
    // 重置后的请求回到「不传 strategy」的全量
    const lastCall = mocks.getEngineDiagnosis.mock.calls.at(-1) ?? [];
    expect(lastCall[0]).toBeUndefined();
  });

  it("本来就是全选时重置不打多余请求", async () => {
    const { loadDiagnosis, resetFilters } = useStrategyDiagnosis();
    await loadDiagnosis();
    resetFilters();
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(1);
  });

  it("重置同时把状态档切回全部", async () => {
    const { loadDiagnosis, onStatusChange, resetFilters, statusFilter } =
      useStrategyDiagnosis();
    await loadDiagnosis();
    onStatusChange("alerting");
    expect(statusFilter.value).toBe("alerting");
    resetFilters();
    expect(statusFilter.value).toBe("all");
  });
});

describe("深链焦点（#3557）", () => {
  it("带 strategy 焦点：首屏只按该策略请求，并把选择回填成它", async () => {
    const focus = ref<DiagnosisFocus | null>({
      symbol: "000001",
      strategy: "swing"
    });
    const { loadDiagnosis, selectedStrategyCodes, highlightSymbol } =
      useStrategyDiagnosis(focus);
    await loadDiagnosis();

    // 一次请求、直接带 code（不是「先全量再筛一次」——真库全量要读遍净值序列）
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledTimes(1);
    expect(mocks.getEngineDiagnosis).toHaveBeenCalledWith(["swing"]);
    // 选择器必须与「这次请求实际用了什么」一致，否则页面显示全选却只有一条策略的信号
    expect(selectedStrategyCodes.value).toEqual(["swing"]);
    expect(highlightSymbol.value).toBe("000001");
  });

  it("只有 symbol 焦点：策略仍是全量，不传 strategy", async () => {
    const focus = ref<DiagnosisFocus | null>({
      symbol: "000001",
      strategy: null
    });
    const { loadDiagnosis, highlightSymbol } = useStrategyDiagnosis(focus);
    await loadDiagnosis();

    const [firstArg] = mocks.getEngineDiagnosis.mock.calls[0];
    expect(firstArg).toBeUndefined();
    expect(highlightSymbol.value).toBe("000001");
  });

  it("resetFilters 清空焦点：高亮与提示条随之消失", async () => {
    const focus = ref<DiagnosisFocus | null>({
      symbol: "000001",
      strategy: "swing"
    });
    const { loadDiagnosis, resetFilters, highlightSymbol, focusStrategy } =
      useStrategyDiagnosis(focus);
    await loadDiagnosis();
    expect(focusStrategy.value).toBe("swing");

    resetFilters();

    expect(focus.value).toBeNull();
    expect(highlightSymbol.value).toBeNull();
    expect(focusStrategy.value).toBeNull();
  });

  it("无焦点时行为与改造前一致（回归）", async () => {
    const { loadDiagnosis, selectedStrategyCodes, highlightSymbol } =
      useStrategyDiagnosis();
    await loadDiagnosis();

    const [firstArg] = mocks.getEngineDiagnosis.mock.calls[0];
    expect(firstArg).toBeUndefined();
    expect(selectedStrategyCodes.value).toEqual(["trend_following", "swing"]);
    expect(highlightSymbol.value).toBeNull();
  });
});

describe("「立即检查提醒」提示文案（§6.1 改动点 3）", () => {
  it("有新增时分别报出配比与状态变化两个分项", async () => {
    mocks.refreshStrategyReminders.mockResolvedValue({
      data: { created: 2, allocation_created: 1, signal_created: 1 },
      message: "ok"
    });
    const { refreshReminders } = useAllocationTargets();
    await refreshReminders();

    expect(mocks.messageSuccess).toHaveBeenCalledTimes(1);
    const text = mocks.messageSuccess.mock.calls[0][0] as string;
    expect(text).toContain("新增 2 条提醒");
    expect(text).toContain("配比 1");
    expect(text).toContain("状态变化 1");
    expect(text).toContain("铃铛");
  });

  it("没有新增时不再说「当前没有越线的配比」（引入信号段后已不准确）", async () => {
    mocks.refreshStrategyReminders.mockResolvedValue({
      data: { created: 0, allocation_created: 0, signal_created: 0 },
      message: "ok"
    });
    const { refreshReminders } = useAllocationTargets();
    await refreshReminders();

    expect(mocks.messageInfo).toHaveBeenCalledWith("当前没有新的提醒");
    expect(mocks.messageInfo).not.toHaveBeenCalledWith("当前没有越线的配比");
  });
});
