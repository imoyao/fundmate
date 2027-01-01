import { describe, expect, it } from "vitest";
import {
  bareManagerCode,
  canStartCompare,
  candidateMetaText,
  dialogTitle,
  filterCompareCandidates,
  startCompareLabel,
  symbolForKind
} from "../compareAddModel";

const items = [
  { code: "110016", name: "基金甲", type: "fund" },
  {
    code: "MGR_ABC123",
    name: "张经理",
    type: "manager",
    extra: { company: "易方达" }
  },
  { code: "000300", name: "沪深300", type: "index" }
];

describe("CompareAddDialog 纯逻辑（design §10.1）", () => {
  it("按当前品类过滤，不把其它品类塞进本篮", () => {
    expect(
      filterCompareCandidates("fund", items).map(item => item.symbol)
    ).toEqual(["110016"]);
    expect(
      filterCompareCandidates("index", items).map(item => item.symbol)
    ).toEqual(["000300"]);
  });

  it("经理码剥 MGR_ 前缀并小写；公司进 meta", () => {
    const [manager] = filterCompareCandidates("manager", items);
    expect(manager.symbol).toBe("abc123");
    expect(manager.name).toBe("张经理");
    expect(manager.company).toBe("易方达");
    expect(bareManagerCode("mgr_ABC123")).toBe("abc123");
    expect(bareManagerCode("")).toBe("");
  });

  it("经理候选次要行只显所属公司，不含 MGR_ 前缀也不含 12 位裸哈希", () => {
    const raw = {
      code: "MGR_c48b9f4a2e31",
      name: "张坤",
      type: "manager",
      extra: { company: "易方达基金" }
    };
    const [candidate] = filterCompareCandidates("manager", [raw]);
    // symbol 仍保留裸哈希作为 key / 入篮标识，但不进正文
    expect(candidate.symbol).toBe("c48b9f4a2e31");

    const meta = candidateMetaText(candidate, "manager");
    expect(meta).toBe("易方达基金");
    expect(meta).not.toContain("MGR_");
    expect(meta).not.toContain("mgr_");
    expect(meta).not.toMatch(/[0-9a-f]{12}/);
    expect(meta).not.toContain("c48b9f4a2e31");
  });

  it("经理候选无公司时次要行为空串（调用方据此不渲染该行）", () => {
    const [candidate] = filterCompareCandidates("manager", [
      { code: "MGR_c48b9f4a2e31", name: "张坤", type: "manager" }
    ]);
    expect(candidate.company).toBe("");
    expect(candidateMetaText(candidate, "manager")).toBe("");
  });

  it("非经理候选次要行维持「编码 · 公司（有则拼）」原样", () => {
    const [fund] = filterCompareCandidates("fund", items);
    expect(candidateMetaText(fund, "fund")).toBe("110016");
    expect(
      candidateMetaText({ symbol: "110016", company: "某公司" }, "fund")
    ).toBe("110016 · 某公司");
  });

  it("非经理品类不改写代码", () => {
    expect(symbolForKind("fund", { code: "110016" })).toBe("110016");
  });

  it("开始对比的文案与闸门：不足 2 个不给开始", () => {
    expect(canStartCompare(1)).toBe(false);
    expect(startCompareLabel(1)).toBe("再选 1 个");
    expect(canStartCompare(2)).toBe(true);
    expect(startCompareLabel(2)).toBe("开始对比（2）");
  });

  it("标题按品类区分", () => {
    expect(dialogTitle("manager")).toBe("添加对比基金经理");
  });
});
