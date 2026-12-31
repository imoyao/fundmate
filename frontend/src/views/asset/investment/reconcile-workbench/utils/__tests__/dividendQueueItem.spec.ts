/**
 * 分红证据缺口并入待办队列的回归网（2026-12-21）。
 *
 * 钉住四件事：
 * 1. remedy.action 决定归属：add_buy_flow→supplement，recompute→repair（不新开第四类）；
 * 2. 会话内重算过的持仓标 undoable（读 source.dividendRecomputeLogIds），渲染层只读；
 * 3. 来源标签覆盖为「分红记账证据」，不误用 E 域默认「分红扣税」；
 * 4. 抽屉能取到产品标识与流水取数键（reconItemAsset / reconTrailQuery 认识 dividend）。
 */
import { describe, expect, it } from "vitest";
import type { DividendEvidenceItem } from "@/api/reconciliation";
import { buildReconQueue, type ReconQueueSource } from "../reconQueue";
import { reconItemAsset, reconTrailQuery } from "../reconDrawer";
import { dividendActionLabel, dividendActionsOf } from "../dividendAction";

function evidence(
  over: Partial<DividendEvidenceItem> = {}
): DividendEvidenceItem {
  return {
    position_id: 42,
    symbol: "SH600519",
    name: "贵州茅台",
    asset_type: "fund",
    ledger_id: 7,
    account_name: "测试账户",
    quantity_now: 100,
    dividend_count: 3,
    first_dividend_date: "2026-01-05",
    first_buy_date: "2026-03-01",
    reason: "dividend_before_buy",
    recomputable: true,
    remedy: { action: "recompute", hint: "按真实持有重算" },
    ...over
  };
}

function source(
  items: DividendEvidenceItem[],
  logIds: number[] = []
): ReconQueueSource {
  return {
    discrepancies: [],
    eItems: [],
    ghostGroups: [],
    ghostIgnored: [],
    taxItems: [],
    dividendEvidence: items,
    dividendRecomputeLogIds: logIds,
    dangling: null,
    orphan: null
  };
}

describe("分红证据并入待办队列", () => {
  it("recompute → repair，补买入流水 → supplement，不新开第四类", () => {
    const items = buildReconQueue(
      source([
        evidence({ position_id: 1, remedy: { action: "recompute", hint: "" } }),
        evidence({
          position_id: 2,
          reason: "no_buy_flow",
          first_buy_date: null,
          recomputable: false,
          remedy: { action: "add_buy_flow", hint: "" }
        })
      ])
    );
    const a = items.find(i => i.id === "dividend-1")!;
    const b = items.find(i => i.id === "dividend-2")!;
    expect(a.task).toBe("repair");
    expect(a.actionLabel).toBe("重算分红");
    expect(b.task).toBe("supplement");
    expect(b.actionLabel).toBe("补买入流水");
  });

  it("历史买入缺数量/份额 → supplement，补数量，不误报成「分红在买入前」", () => {
    const row = evidence({
      position_id: 5,
      reason: "buy_flow_missing_shares",
      first_buy_date: "2023-02-17",
      recomputable: false,
      remedy: { action: "fill_buy_shares", hint: "请给历史买入补上数量" }
    });
    const item = buildReconQueue(source([row])).find(
      i => i.id === "dividend-5"
    )!;
    expect(item.task).toBe("supplement");
    expect(item.actionLabel).toBe("补买入数量");
    expect(item.summary).toBe("有买入记录，但缺数量/份额。");
    expect(item.facts.join(" ")).toContain("2023-02-17");
    expect(item.tip).toContain("没记数量/份额");
    expect(dividendActionsOf(row, false)).toEqual(["goTrail"]);
    expect(dividendActionLabel(row, "goTrail")).toBe("去补买入数量");
  });

  it("无自动现金分红早于买入 → manual_review，不提供空转的重算按钮", () => {
    const row = evidence({
      position_id: 3,
      reason: "dividend_before_buy_manual",
      recomputable: false,
      remedy: { action: "manual_review", hint: "请人工核对" }
    });
    const item = buildReconQueue(source([row])).find(
      i => i.id === "dividend-3"
    )!;
    expect(item.task).toBe("repair");
    expect(item.actionLabel).toBe("核对分红流水");
    // 重复长句不再占卡片正文：外显只留「需要手工核对」，完整口径在 hover
    expect(item.summary).toBe("");
    expect(item.tip).toContain("人工核对");
    expect(item.stateReason).toContain("手工核对");
    expect(item.stateReasonScope).toBe("drawer");
    expect(dividendActionsOf(row, false)).toEqual(["goTrail"]);
    expect(dividendActionLabel(row, "goTrail")).toBe("查看分红流水");
  });

  it("来源标签覆盖为「分红记账证据」，不是 E 域默认「分红扣税」", () => {
    const item = buildReconQueue(source([evidence()])).find(
      i => i.id === "dividend-42"
    )!;
    expect(item.sourceLabel).toBe("分红记账证据");
    expect(item.sourceLabel).not.toBe("分红扣税");
  });

  it("会话内重算过才标 undoable，未重算的不标", () => {
    const withLog = buildReconQueue(source([evidence()], [42])).find(
      i => i.id === "dividend-42"
    )!;
    const noLog = buildReconQueue(source([evidence()])).find(
      i => i.id === "dividend-42"
    )!;
    expect(withLog.undoable).toBe(true);
    expect(noLog.undoable).toBe(false);
  });

  it("完整口径进 tip（hover 才展开），卡片常驻只留短句", () => {
    const item = buildReconQueue(source([evidence()])).find(
      i => i.id === "dividend-42"
    )!;
    expect(item.tip).toContain("建仓前的分红不该记");
    expect(item.tip!.length).toBeGreaterThan(item.summary.length);
    expect(item.summary).toBe("分红记在建仓前，不该记。");
    expect(item.summary).not.toContain("分红只在能确认");
  });

  it("抽屉能取到产品标识与流水取数键（含账本）", () => {
    const payload = buildReconQueue(source([evidence()])).find(
      i => i.id === "dividend-42"
    )!.payload;
    expect(reconItemAsset(payload)).toEqual({
      symbol: "SH600519",
      name: "贵州茅台"
    });
    expect(reconTrailQuery(payload)).toEqual({
      symbol: "SH600519",
      ledgerId: 7
    });
  });
});
