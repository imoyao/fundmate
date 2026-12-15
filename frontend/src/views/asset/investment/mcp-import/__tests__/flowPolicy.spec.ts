import { describe, expect, it } from "vitest";

import type { McpFlowPolicy } from "@/api/mcp";
import { flowChoicesOf } from "../flowPolicy";

function policy(over: Partial<McpFlowPolicy> = {}): McpFlowPolicy {
  return {
    ledger: { id: 1, name: "测试账本" },
    ledger_empty: true,
    default_mode: "opening",
    modes: ["opening", "history"],
    ...over
  };
}

describe("flowChoicesOf", () => {
  it("空账本：两种都可选，不固定（默认期初建仓由后端 default_mode 决定）", () => {
    expect(flowChoicesOf(policy())).toEqual({
      fixed: null,
      options: ["opening", "history"]
    });
  });

  it("非空账本：只给历史流水并固定它，期初建仓不出现", () => {
    const choices = flowChoicesOf(
      policy({
        ledger_empty: false,
        default_mode: "history",
        modes: ["history"]
      })
    );
    expect(choices).toEqual({ fixed: "history", options: ["history"] });
    expect(choices.options).not.toContain("opening");
  });

  it("丢弃重复与未知方式，避免渲染不存在的选项", () => {
    const choices = flowChoicesOf(
      policy({
        modes: ["history", "history", "opening"] as McpFlowPolicy["modes"]
      })
    );
    expect(choices).toEqual({ fixed: null, options: ["history", "opening"] });
  });

  it("空 modes 也给出可用兜底 fixed=history，不留空白选择态", () => {
    const choices = flowChoicesOf(policy({ modes: [] }));
    expect(choices.fixed).toBe("history");
    expect(choices.options).toEqual([]);
  });
});
