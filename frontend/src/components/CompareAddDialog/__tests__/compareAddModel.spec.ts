import { describe, expect, it } from "vitest";
import {
  bareManagerCode,
  canStartCompare,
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
