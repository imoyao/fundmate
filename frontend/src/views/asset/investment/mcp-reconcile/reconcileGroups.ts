// 对账结果的「分组」口径（#3328）。
//
// 为什么单独成文件：分组顺序、每组标题与提示语是**产品判断**，不是渲染细节——
// 「只有上游有」和「成本价不一致」要求的动作完全不同，提示语写错会直接把用户
// 引去改错地方。放在纯函数里才测得住（页面只负责循环渲染）。

import type { McpReconcileRow, McpReconcileStatus } from "@/api/mcp";

export type ReconcilePriority = "first" | "check" | "low" | "none";

export interface ReconcileGroupDef {
  status: McpReconcileStatus;
  title: string;
  /** 一句话说清「这类差异意味着什么、该先查哪」 */
  hint: string;
  /** 行动紧急度：first=先处理 / check=待核对 / low=通常无需处理 / none=无需处理 */
  priority: ReconcilePriority;
  rows: McpReconcileRow[];
}

/**
 * 展示顺序 = 该先处理的程度，不是状态枚举顺序（#3328 初版按枚举写死，UX 重做改为行动序）。
 * 数量差可能记错账 → 第一；成本差多是上游含费用 → 收起；一致项不是待办 → 摘要。
 */
const GROUP_DEFS: {
  status: McpReconcileStatus;
  title: string;
  hint: string;
  priority: ReconcilePriority;
}[] = [
  {
    status: "quantity_diff",
    title: "数量不一致",
    hint: "同一个标的，持仓数量对不上——优先核对本地流水，而不是直接改持仓。",
    priority: "first"
  },
  {
    status: "only_upstream",
    title: "只有上游有",
    hint: "本地账本里没有这些标的：可能是本地漏记，也可能是账本选错了。",
    priority: "check"
  },
  {
    status: "only_local",
    title: "只有本地有",
    hint: "上游账户里没有这些标的：本地可能多记、上游可能已清仓，也可能是口径差（货币基金 / 现金理财未必出现在上游持仓里）。",
    priority: "check"
  },
  {
    status: "market_value_diff",
    title: "市值不一致",
    hint: "上游只提供持仓市值（没有份额与成本），差异可能来自份额差或估值日不同——优先核对本地流水与行情。",
    priority: "check"
  },
  {
    status: "cost_diff",
    title: "成本价不一致",
    hint: "数量一致、成本不同：上游成本常含费用或按摊薄计算，未必是你记错了。",
    priority: "low"
  },
  {
    status: "match",
    title: "一致",
    hint: "数量与成本都在容差内，无需处理。",
    priority: "none"
  }
];

/** 按状态分组；空组不返回（页面不必再判 length） */
export function buildReconcileGroups(
  rows: McpReconcileRow[]
): ReconcileGroupDef[] {
  return GROUP_DEFS.map(def => ({
    ...def,
    rows: rows.filter(row => row.status === def.status)
  })).filter(group => group.rows.length > 0);
}

/** 需要用户处理的组（一致项不算待办，用于「还有 N 项要核对」这类结论） */
export function countPendingRows(rows: McpReconcileRow[]): number {
  return rows.filter(row => row.status !== "match").length;
}
