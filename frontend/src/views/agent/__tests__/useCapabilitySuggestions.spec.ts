import { describe, expect, it } from "vitest";
import type { AgentCapability } from "@/api/agent";
import {
  selectSuggestions,
  SUGGESTION_DEBOUNCE_MS,
  SUGGESTION_LIMIT
} from "../useCapabilitySuggestions";

function cap(
  key: string,
  extra: Partial<AgentCapability> = {}
): AgentCapability {
  return {
    key,
    label: key,
    hint: "",
    group: "account",
    arg_mode: "none",
    arg_schema: {},
    triggers: [],
    source: "tool",
    boundary: "",
    is_new: false,
    icon_key: "",
    requires_flag: null,
    requires_connection: null,
    connection_name: null,
    connected: true,
    ...extra
  };
}

const catalog: AgentCapability[] = [
  cap("good-business", {
    label: "好生意",
    triggers: ["好生意", "生意模式", "护城河"]
  }),
  cap("get_manager_tenure_returns", {
    label: "经理任期收益",
    triggers: ["任期", "历任经理"]
  }),
  cap("get_assets_overview", { label: "资产总览", triggers: ["资产"] }),
  cap("get_fund_profile", {
    label: "基金档案",
    hint: "查基金的基本档案信息",
    triggers: ["档案"]
  })
];

describe("selectSuggestions：输入时浮现能力", () => {
  it("空输入 / 全空白返回空（不打扰）", () => {
    expect(selectSuggestions(catalog, "")).toEqual([]);
    expect(selectSuggestions(catalog, "   ")).toEqual([]);
  });

  it("无关输入返回空", () => {
    expect(selectSuggestions(catalog, "今天天气怎么样")).toEqual([]);
  });

  it("trigger 命中优先，按相关度降序", () => {
    const got = selectSuggestions(catalog, "好生意和任期");
    expect(got.map(c => c.key)).toEqual([
      "good-business",
      "get_manager_tenure_returns"
    ]);
  });

  it("label 命中降级匹配（无 trigger 命中时）", () => {
    const onlyLabel = [cap("x", { label: "资产总览" })];
    expect(
      selectSuggestions(onlyLabel, "我的资产总览").map(c => c.key)
    ).toEqual(["x"]);
  });

  it("hint 命中再降级匹配", () => {
    const onlyHint = [
      cap("y", { label: "档案", hint: "查基金的基本档案信息" })
    ];
    expect(selectSuggestions(onlyHint, "基本档案信息").map(c => c.key)).toEqual(
      ["y"]
    );
  });

  it("上限 3：命中超过 3 个只取前 3", () => {
    const many = [
      cap("a", { label: "A", triggers: ["基金"] }),
      cap("b", { label: "B", triggers: ["基金"] }),
      cap("c", { label: "C", triggers: ["基金"] }),
      cap("d", { label: "D", triggers: ["基金"] })
    ];
    const got = selectSuggestions(many, "基金");
    expect(got).toHaveLength(SUGGESTION_LIMIT);
    expect(got.map(c => c.key)).toEqual(["a", "b", "c"]);
  });

  it("去重：同名 key 只浮现一次", () => {
    const dup = [
      cap("same", { label: "资产", triggers: ["资产"] }),
      cap("same", { label: "资产", triggers: ["资产"] })
    ];
    expect(selectSuggestions(dup, "资产").map(c => c.key)).toEqual(["same"]);
  });

  it("limit=0 返回空", () => {
    expect(selectSuggestions(catalog, "资产", 0)).toEqual([]);
  });

  it("防抖常量落在合理区间（吞按键但不迟钝）", () => {
    expect(SUGGESTION_DEBOUNCE_MS).toBeGreaterThanOrEqual(100);
    expect(SUGGESTION_DEBOUNCE_MS).toBeLessThanOrEqual(300);
  });
});
