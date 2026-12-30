/**
 * 探市「同类百分位」榜的展示口径与取数状态回归网。
 *
 * 榜单口径完全由后端 /api/market/manager-score-board/ 决定：前端只格式化、切榜、
 * 如实展示空态 / 失败态与截断人数；不筛选、不排序、不拿 0 冒充缺失。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ManagerScoreBoard,
  ManagerScoreRow,
  ManagerScoreValues
} from "@/api/managerScoreBoard";
import {
  MANAGER_SCORE_DIMENSIONS,
  boardCountText,
  formatRowScore,
  formatScorePercentile,
  medalClass,
  scoreOf,
  scoreTitle
} from "../managerScoreDisplay";
import { useManagerScoreBoard } from "../useManagerScoreBoard";

const { getManagerScoreBoardMock } = vi.hoisted(() => ({
  getManagerScoreBoardMock: vi.fn()
}));

vi.mock("@/api/managerScoreBoard", () => ({
  getManagerScoreBoard: getManagerScoreBoardMock
}));

const KEY_ORDER = [
  "overall",
  "profitability",
  "stability",
  "stock_selection",
  "timing",
  "risk_control",
  "individual"
] as const;

function row(
  mgr_code: string,
  scores: Partial<ManagerScoreValues> = {}
): ManagerScoreRow {
  return {
    mgr_code,
    manager_name: `经理${mgr_code}`,
    company_name: "示例基金",
    as_of: "2026-12-18",
    scores: {
      overall: null,
      profitability: null,
      stability: null,
      stock_selection: null,
      timing: null,
      risk_control: null,
      individual: null,
      ...scores
    },
    overall_rank: 35,
    overall_peer_count: 3513
  };
}

const rowA = row("a1", { overall: 99.0, profitability: 98.01 });
const rowB = row("b2", { overall: 85.5, profitability: 92.3 });

function board(
  key: string,
  title: string,
  managers: ManagerScoreRow[],
  total = managers.length
): ManagerScoreBoard {
  return {
    key,
    title,
    description: "同类百分位前 20%（≥ 80）",
    total,
    managers
  };
}

function payloadOf(boards: ManagerScoreBoard[]) {
  return {
    data: {
      as_of: "2026-12-25",
      stale: false,
      threshold: 80,
      total_scored: 638,
      empty_message: "",
      boards
    },
    message: "success"
  };
}

const FULL_BOARDS = [
  board("overall", "综合百分位", [rowA, rowB]),
  board("profitability", "盈利能力", [rowB]),
  board("stability", "业绩稳定性", []),
  board("stock_selection", "选股能力", []),
  board("timing", "择时能力", []),
  board("risk_control", "风险控制", []),
  board("individual", "个人能力", [])
];

describe("formatScorePercentile / scoreOf：缺失显示「—」，不拿 0 冒充", () => {
  it("有效百分位保留一位小数并带 %", () => {
    expect(formatScorePercentile(99)).toBe("99.0%");
    expect(formatScorePercentile(98.01)).toBe("98.0%");
    expect(formatScorePercentile(0)).toBe("0.0%");
  });

  it("null / undefined / 非有限值显示「—」", () => {
    expect(formatScorePercentile(null)).toBe("—");
    expect(formatScorePercentile(undefined)).toBe("—");
    expect(formatScorePercentile(Number.NaN)).toBe("—");
  });

  it("scoreOf 取行内原始值，缺失为 null；formatRowScore 走同一口径", () => {
    expect(scoreOf(rowA, "overall")).toBe(99.0);
    expect(scoreOf(rowA, "timing")).toBeNull();
    expect(formatRowScore(rowA, "overall")).toBe("99.0%");
    expect(formatRowScore(rowA, "timing")).toBe("—");
  });
});

describe("MANAGER_SCORE_DIMENSIONS：7 个维度固定顺序（综合在前）", () => {
  it("key 顺序与后端 HTBR_ASPECTS 一致，label 为中文名", () => {
    expect(MANAGER_SCORE_DIMENSIONS.map(dim => dim.key)).toEqual([
      ...KEY_ORDER
    ]);
    expect(MANAGER_SCORE_DIMENSIONS.map(dim => dim.label)).toEqual([
      "综合百分位",
      "盈利能力",
      "业绩稳定性",
      "选股能力",
      "择时能力",
      "风险控制",
      "个人能力"
    ]);
  });
});

describe("boardCountText：截断要如实写", () => {
  it("未截断时只写总人数", () => {
    expect(boardCountText(175, 175)).toBe("共 175 位");
    expect(boardCountText(1, 1)).toBe("共 1 位");
  });

  it("total 大于实际展示行数时写明「展示前 M 位」", () => {
    expect(boardCountText(320, 200)).toBe("共 320 位 · 展示前 200 位");
    expect(boardCountText(500, 1)).toBe("共 500 位 · 展示前 1 位");
  });

  it("脏数据不产生负数或 NaN 文案", () => {
    expect(boardCountText(null, 0)).toBe("共 0 位");
    expect(boardCountText(Number.NaN, 3)).toBe("共 0 位");
  });
});

describe("medalClass / scoreTitle：名次与悬停说明", () => {
  it("前三名复用金银铜类名，其余无类名", () => {
    expect(medalClass(1)).toBe("ms-medal--gold");
    expect(medalClass(2)).toBe("ms-medal--silver");
    expect(medalClass(3)).toBe("ms-medal--bronze");
    expect(medalClass(4)).toBe("");
    expect(medalClass(0)).toBe("");
    expect(medalClass(1.5)).toBe("");
  });

  it("综合列悬停补综合排名，其余列只写百分位截止日", () => {
    expect(scoreTitle(rowA, "overall")).toBe(
      "综合排名 第 35 名 · 共 3513 人；百分位数据截至 2026-12-18"
    );
    expect(scoreTitle(rowA, "timing")).toBe("百分位数据截至 2026-12-18");
    expect(scoreTitle({ ...rowA, as_of: null }, "timing")).toBeUndefined();
  });
});

describe("useManagerScoreBoard：取数、7 榜选项与切榜取行", () => {
  beforeEach(() => {
    getManagerScoreBoardMock.mockReset();
  });

  it("加载前是 loading，加载后按 activeKey 默认取第一张榜（overall）的行", async () => {
    getManagerScoreBoardMock.mockResolvedValue(payloadOf(FULL_BOARDS));
    const state = useManagerScoreBoard();
    expect(state.loading.value).toBe(true);

    await state.load();

    expect(state.loading.value).toBe(false);
    expect(state.failed.value).toBe(false);
    expect(state.asOf.value).toBe("2026-12-25");
    expect(state.activeKey.value).toBe("overall");
    expect(state.activeBoard.value?.key).toBe("overall");
    expect(state.rows.value.map(item => item.mgr_code)).toEqual(["a1", "b2"]);
  });

  it("7 张榜的选项顺序即后端 boards 顺序，label 取 board.title", async () => {
    getManagerScoreBoardMock.mockResolvedValue(payloadOf(FULL_BOARDS));
    const state = useManagerScoreBoard();
    await state.load();
    expect(state.boardOptions.value.map(opt => opt.value)).toEqual([
      ...KEY_ORDER
    ]);
    expect(state.boardOptions.value.map(opt => opt.label)).toEqual([
      "综合百分位",
      "盈利能力",
      "业绩稳定性",
      "选股能力",
      "择时能力",
      "风险控制",
      "个人能力"
    ]);
  });

  it("切 activeKey 后按当前维度取行（不重排、不筛选）", async () => {
    getManagerScoreBoardMock.mockResolvedValue(payloadOf(FULL_BOARDS));
    const state = useManagerScoreBoard();
    await state.load();

    state.activeKey.value = "profitability";

    expect(state.activeBoard.value?.title).toBe("盈利能力");
    expect(state.rows.value.map(item => item.mgr_code)).toEqual(["b2"]);
  });

  it("无数据：boards 为空、activeBoard 为 null、保留后端空态文案", async () => {
    getManagerScoreBoardMock.mockResolvedValue({
      data: {
        as_of: null,
        stale: true,
        threshold: 80,
        total_scored: 0,
        empty_message: "暂无同类百分位数据",
        boards: []
      },
      message: "success"
    });
    const state = useManagerScoreBoard();
    await state.load();

    expect(state.failed.value).toBe(false);
    expect(state.boardOptions.value).toEqual([]);
    expect(state.activeBoard.value).toBeNull();
    expect(state.rows.value).toEqual([]);
    expect(state.asOf.value).toBe("");
    expect(state.emptyMessage.value).toBe("暂无同类百分位数据");
    expect(state.stale.value).toBe(true);
  });

  it("取数失败：failed 置真、不造样例数据，文案诚实", async () => {
    getManagerScoreBoardMock.mockRejectedValue(new Error("network"));
    const state = useManagerScoreBoard();
    await state.load();

    expect(state.loading.value).toBe(false);
    expect(state.failed.value).toBe(true);
    expect(state.boardOptions.value).toEqual([]);
    expect(state.rows.value).toEqual([]);
    expect(state.emptyMessage.value).toBe("数据暂时取不到，请稍后重试");
  });
});
