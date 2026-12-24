/**
 * 结构清单前端纯逻辑回归网（#1943 P1）。
 *
 * 判据重点：
 * 1. 缺数是「—」不是 0（「算不出来」与「算出来是 0%」是两件事）；
 * 2. 四档计数全部列出（0 也显示，缺一条会被读成「没查」）；
 * 3. 不可用时返回不可用（上层显示 reason），不摆一排空壳。
 */
import { describe, it, expect } from "vitest";
import {
  checklistUsable,
  formatValuePct,
  levelClass,
  needsAttention,
  subjectOf,
  summarySegments
} from "../structureChecklistModel";
import type {
  PortfolioStructureChecklist,
  PortfolioStructureChecklistItem
} from "@/api/holdingOverlap";

const item = (
  over: Partial<PortfolioStructureChecklistItem> = {}
): PortfolioStructureChecklistItem => ({
  key: "manager_concentration",
  title: "同一基金经理集中",
  level: "alert",
  level_label: "需核查",
  value_pct: 50,
  subject: "经理甲",
  threshold_text: "红 >40% / 黄 >25%",
  note: null,
  detail: "2 只基金合计",
  ...over
});

const checklist = (
  over: Partial<PortfolioStructureChecklist> = {}
): PortfolioStructureChecklist => ({
  available: true,
  reason: null,
  source: "positions / funds",
  as_of: "2026-12-23",
  age_note: "四项均来自当前持仓市值",
  items: [item()],
  counts: { alert: 1, watch: 0, ok: 0, unknown: 3 },
  caveats: ["两条同属一份同源风险，不做累加"],
  disclaimer: "客观参考，非投资建议",
  ...over
});

describe("结构清单值文案", () => {
  it("缺数是「—」不是 0", () => {
    expect(formatValuePct(null)).toBe("—");
    expect(formatValuePct(undefined)).toBe("—");
    expect(formatValuePct(0)).toBe("0.00%");
    expect(formatValuePct(46)).toBe("46.00%");
  });

  it("主体名拼在值前面，无主体时为空串", () => {
    expect(subjectOf(item())).toBe("经理甲 ");
    expect(subjectOf(item({ subject: null }))).toBe("");
  });
});

describe("档位修饰类与计数", () => {
  it("四档给对应修饰类，未知档落 unknown（不落 ok）", () => {
    expect(levelClass("alert")).toBe("is-alert");
    expect(levelClass("watch")).toBe("is-watch");
    expect(levelClass("ok")).toBe("is-ok");
    expect(levelClass("unknown")).toBe("is-unknown");
    expect(levelClass("something-else")).toBe("is-unknown");
  });

  it("四档计数全列出（0 也显示）", () => {
    const segs = summarySegments(checklist());
    expect(segs.map(s => s.level)).toEqual(["alert", "watch", "ok", "unknown"]);
    expect(segs.map(s => s.count)).toEqual([1, 0, 0, 3]);
    expect(summarySegments(null)).toEqual([]);
  });

  it("需核查或留意才算「需要关注」——数据不足不等于问题项", () => {
    expect(needsAttention(checklist())).toBe(true);
    expect(
      needsAttention(
        checklist({ counts: { alert: 0, watch: 0, ok: 1, unknown: 3 } })
      )
    ).toBe(false);
    expect(needsAttention(null)).toBe(false);
  });
});

describe("可用性判定", () => {
  it("available 但没条目 → 不可用（不摆空壳）", () => {
    expect(checklistUsable(checklist())).toBe(true);
    expect(checklistUsable(checklist({ items: [] }))).toBe(false);
    expect(checklistUsable(checklist({ available: false }))).toBe(false);
    expect(checklistUsable(null)).toBe(false);
  });
});
