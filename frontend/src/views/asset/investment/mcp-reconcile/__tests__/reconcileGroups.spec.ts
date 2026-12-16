import { describe, expect, it } from "vitest";

import type { McpReconcileRow } from "@/api/mcp";
import { buildReconcileGroups, countPendingRows } from "../reconcileGroups";

function row(
  status: McpReconcileRow["status"],
  code = "03690"
): McpReconcileRow {
  return {
    code,
    name: "美团-W",
    status,
    upstream: {
      quantity: 200,
      costPrice: 74.6,
      currentPrice: 74.6,
      marketValue: 14920,
      profit: null,
      holdDays: null
    },
    local: null,
    diff: { quantity: null, costPrice: null, costPct: null, marketValue: null }
  };
}

describe("buildReconcileGroups", () => {
  it("按「该先处理」的顺序返回：数量差第一、成本差倒数第二、一致末位", () => {
    const groups = buildReconcileGroups([
      row("match", "A"),
      row("cost_diff", "B"),
      row("only_local", "C"),
      row("only_upstream", "D"),
      row("market_value_diff", "F"),
      row("quantity_diff", "E")
    ]);
    expect(groups.map(group => group.status)).toEqual([
      "quantity_diff",
      "only_upstream",
      "only_local",
      "market_value_diff",
      "cost_diff",
      "match"
    ]);
    expect(groups.map(group => group.priority)).toEqual([
      "first",
      "check",
      "check",
      "check",
      "low",
      "none"
    ]);
  });

  it("空组不返回（页面不用再判 length）", () => {
    const groups = buildReconcileGroups([row("only_upstream")]);
    expect(groups).toHaveLength(1);
    expect(groups[0].status).toBe("only_upstream");
  });

  it("每行只落进自己那一组", () => {
    const groups = buildReconcileGroups([
      row("only_upstream", "A"),
      row("only_upstream", "B"),
      row("match", "C")
    ]);
    expect(groups[0].rows.map(r => r.code)).toEqual(["A", "B"]);
    expect(groups[1].rows.map(r => r.code)).toEqual(["C"]);
  });

  it("空输入返回空数组（不是五个空组）", () => {
    expect(buildReconcileGroups([])).toEqual([]);
  });
});

describe("countPendingRows", () => {
  it("一致项不算待办", () => {
    expect(
      countPendingRows([row("match"), row("match"), row("cost_diff")])
    ).toBe(1);
  });

  it("全是待办时等于行数", () => {
    expect(countPendingRows([row("only_local"), row("quantity_diff")])).toBe(2);
  });
});
