/**
 * 逐条移除识别候选（工作台候选面板的「移除」按钮）。
 *
 * 背景：候选面板是只读表，只有「丢弃整批」和「确认入库」两个动作。识别结果里
 * 只要有一条明显不对（缺代码、名称认错、金额离谱），用户唯一的选择是把整批扔掉
 * 重识别——为了删一行赔上一整批。`dropCandidateAt` 就是那条「只删这一行」。
 *
 * 判据只盯两件容易错的事：
 * 1. **序号是 kind 内的序号**，不是全局下标——面板按 kind 过滤后渲染，用户点的
 *    「交易候选第 2 行」在混合数组里可能是第 5 个元素；
 * 2. **另一类候选的顺序与内容原样保留**——删持仓候选不能动到交易候选。
 */
import { describe, expect, it } from "vitest";
import { dropCandidateAt } from "../useReconDraft";
import type { RecognizerCandidate } from "../useReconDraft";

function txn(symbol: string): RecognizerCandidate {
  return { kind: "txn", symbol, name: `交易${symbol}` } as RecognizerCandidate;
}

function holding(symbol: string): RecognizerCandidate {
  return {
    kind: "holding",
    symbol,
    name: `持仓${symbol}`
  } as RecognizerCandidate;
}

describe("dropCandidateAt（逐条移除候选）", () => {
  it("按 kind 内序号删除，不受另一类候选干扰", () => {
    // 混合数组：txn0 在全局第 0 位，txn1 在第 3 位
    const list = [txn("A"), holding("X"), holding("Y"), txn("B")];

    const next = dropCandidateAt(list, "txn", 1);

    expect(next.map(c => `${c.kind}:${c.symbol}`)).toEqual([
      "txn:A",
      "holding:X",
      "holding:Y"
    ]);
  });

  it("删持仓候选时，交易候选的顺序与内容完全不变", () => {
    const list = [txn("A"), holding("X"), txn("B"), holding("Y")];

    const next = dropCandidateAt(list, "holding", 0);

    expect(next.filter(c => c.kind === "txn")).toEqual([txn("A"), txn("B")]);
    expect(next.filter(c => c.kind === "holding")).toEqual([holding("Y")]);
  });

  it("序号越界时原样返回（不静默删掉最后一条）", () => {
    const list = [txn("A"), holding("X")];
    expect(dropCandidateAt(list, "txn", 5)).toEqual(list);
    expect(dropCandidateAt(list, "holding", -1)).toEqual(list);
  });

  it("不修改入参（草稿写入失败时内存态不能先变脏）", () => {
    const list = [txn("A"), txn("B")];
    const next = dropCandidateAt(list, "txn", 0);
    expect(list).toHaveLength(2);
    expect(next).toHaveLength(1);
  });
});
