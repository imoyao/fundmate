import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 「去核对 / 去补流水」就地抽屉的接线守卫（2026-12-21 评审稿 §3.2）。
 *
 * 为什么用源码断言：整页跳转是个**静默退化**——用户点按钮后离开对账现场，
 * 功能看起来"能用"（确实跳到了流水页），但操作链被打断，渲染断言测不出来。
 * 这里钉住四件事：不再跳页、两面板都接抽屉、抽屉复用全站唯一流水表、
 * 改完走带对账重算的刷新路径。
 */
const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

const indexSource = read("../../index.vue");
const drawerSource = read("../ReconTrailDrawer.vue");
const composableSource = read("../../composables/useTrailDrawer.ts");

describe("去核对 → 就地抽屉（不跳交易流水页）", () => {
  it("index.vue 不再整页跳 /transactions?symbol=", () => {
    expect(indexSource).not.toContain("goTo(`/transactions?symbol=");
    expect(indexSource).not.toContain("goShareTransactions");
    expect(indexSource).not.toContain("goDividendTransactions");
  });

  it("份额面板与分红队列都接到 openTrailDrawer（分红 2026-12-21 并入队列）", () => {
    // 份额面板直连；分红面板已删，改由队列抽屉的 dividendAction 经 onDividendAction 分发
    expect(indexSource).toContain('@go-transactions="openTrailDrawer"');
    expect(indexSource).toContain('@dividend-action="onDividendAction"');
    expect(indexSource).toContain("openTrailDrawer(row)");
    expect(composableSource).toContain("function openTrailDrawer(");
    // 接线要带写闸门（#3963）：抽屉里能改 / 删流水，快照态不该被打开。
    // 只断言 `useTrailDrawer(reload)` 会让「闸门参数被摘掉」照样通过。
    expect(indexSource).toContain("useTrailDrawer(reload, domains.guardWrite)");
    expect(composableSource).toContain("if (guardWrite?.()) return;");
    expect(indexSource).toContain("<ReconTrailDrawer");
  });

  it("抽屉复用全站唯一流水表组件，不另造第二套", () => {
    expect(drawerSource).toContain("<ReconInvestmentTrail");
    expect(drawerSource).toContain("import ReconInvestmentTrail");
    expect(drawerSource).not.toContain("goTo(");
  });

  it('流水改完走 reload("trail")，先跑域 B 对账再重拉', () => {
    expect(composableSource).toContain('reload("trail")');
    expect(composableSource).not.toContain("void reload();");
  });

  it("已有流水、无买入流水时提供可完成的补记买入入口（#3961）", () => {
    const trailSource = read("../ReconInvestmentTrail.vue");
    expect(indexSource).toContain(':asset-type="trailTarget.assetType"');
    expect(drawerSource).toContain(':asset-type="assetType"');
    expect(drawerSource).toContain("#footer");
    expect(drawerSource).toContain("补记买入流水");
    expect(drawerSource).toContain("trailRef?.addBuy()");
    expect(drawerSource).toContain("trailRef?.reload()");
    expect(trailSource).not.toContain("recon-trail__actions");
    expect(trailSource).toContain("saveErrorPrefill");
    expect(trailSource).toContain('source: "reconcile"');
    expect(trailSource).toContain('router.push("/investment/manual")');
    expect(composableSource).toContain('"asset_type" in item');
  });
});
