import { describe, expect, it } from "vitest";

import type { McpReconcileRow } from "@/api/mcp";
import {
  deltaText,
  localSideText,
  upstreamSideText
} from "../reconcileRowText";

function marketRow(): McpReconcileRow {
  return {
    code: "019053",
    name: "华商元亨混合C",
    status: "market_value_diff",
    upstream: {
      quantity: null,
      costPrice: null,
      currentPrice: null,
      marketValue: 2000,
      profit: -15.04,
      holdDays: null
    },
    local: {
      position_id: 1,
      symbol: "OF019053",
      name: "华商元亨混合C",
      quantity: 1000,
      avgPrice: 1.8,
      marketValue: 1800
    },
    diff: { quantity: null, costPrice: null, costPct: null, marketValue: 200 }
  };
}

describe("连接器市值口径行文案", () => {
  it("上游只有市值时展示市值，不伪造份数", () => {
    const row = marketRow();
    expect(upstreamSideText(row)).toBe("市值 ¥2,000.00");
    expect(localSideText(row)).toBe("1,000 份 · 成本 ¥1.80 · 市值 ¥1,800.00");
  });

  it("市值差展示带方向金额，null 时不补 0", () => {
    const row = marketRow();
    expect(deltaText(row)).toBe("差 +¥200.00");
    expect(
      deltaText({
        ...row,
        diff: { ...row.diff, marketValue: null }
      })
    ).toBe("市值不一致");
  });
});
