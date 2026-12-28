import { describe, expect, it } from "vitest";

import type { WatchlistItem } from "@/api/types";
import {
  alignmentValueOf,
  evidenceOf,
  managerReportRouteOf,
  resolveReportMgrCode
} from "../evidenceAlignment";

function row(overrides: Record<string, unknown> = {}): WatchlistItem {
  return {
    id: 1,
    symbol: "610001",
    market: "CN",
    asset_type: "fund",
    venue: "OTC",
    status: "WATCHING",
    favorite: false,
    favorite_at: null,
    is_pinned: false,
    pinned_at: null,
    add_reason: null,
    notes: null,
    display_name: "复用混合A",
    group_ids: [],
    tag_ids: [],
    ...overrides
  } as WatchlistItem;
}

describe("P6-3 自选页利益一致性事实与经理报告入口", () => {
  it("未披露经理自持时排序键为 null，不把未披露当 0", () => {
    const r = row({
      evidence: {
        alignment_disclosed: false,
        manager_holding_lower_wan: null,
        weighted_minus_time_pp: null
      }
    });
    expect(evidenceOf(r)?.alignment_disclosed).toBe(false);
    expect(alignmentValueOf(r)).toBeNull();
  });

  it("已披露区间按区间下限降序参与排序", () => {
    const r = row({
      evidence: {
        alignment_disclosed: true,
        manager_holding_lower_wan: 50,
        weighted_minus_time_pp: 1.25
      }
    });
    expect(alignmentValueOf(r)).toBe(50);
  });

  it("经理行与基金行都能直达经理研究报告", () => {
    const mgrRow = row({
      symbol: "MGR_ABCDEF123456",
      asset_type: "manager",
      display_name: "李复用"
    });
    expect(resolveReportMgrCode(mgrRow)).toBe("MGR_abcdef123456");
    expect(managerReportRouteOf(mgrRow)).toBe(
      "/manager/MGR_abcdef123456/report"
    );

    const fundRow = row({
      symbol: "610001",
      fund_managers: [
        { code: "MGR_ABCDEF123456", name: "李复用", is_current: true },
        { code: "MGR_OTHER000000", name: "王离任", is_current: false }
      ]
    });
    expect(resolveReportMgrCode(fundRow)).toBe("MGR_abcdef123456");
  });

  it("无关联经理的行不给报告入口", () => {
    expect(resolveReportMgrCode(row({ fund_managers: [] }))).toBeNull();
    expect(managerReportRouteOf(row({ fund_managers: [] }))).toBeNull();
  });
});
