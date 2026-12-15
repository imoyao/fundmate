/**
 * 账户详情页首屏「旁路非阻断」编排守卫。
 *
 * 真机时序（Edge, ledger 13）暴露的问题：批3六个分析组件（收益日历/归因/持仓结构/
 * 穿透/资金流等）在 51ms 内并行发出——批内并行本已成立；但它们整体被推迟到 ≈5s
 * 才发起，因为 onMounted 把两路「与内容区挂载无关」的旁路数据串行 await 在前：
 *
 *   - loadSalesInstitutions（编辑弹窗下拉源，≈0.5s，内部已兜底失败）
 *   - getLedgers（操作栏 + 组合列来源，≈3s，内部已兜底失败）
 *
 * 内容区组件（detail.vue showPnlSections/showDepthAnalysis）只依赖
 * summaryData.ledger_type + 路由 id，与上述两路无关。故把它们改为并行发起、不 await，
 * loading 只等真正的内容前置 Promise.all([summary, holdings, portfolio])。
 *
 * 判据纪律：先剥注释再匹配（本仓踩过注释喂假绿的坑）；且不动 #3654 的「loading
 * 只翻一次」与 200ms 骨架阈值——那是另一条守卫（detailSkeletonMountGuard）的职责。
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const code = readFileSync(
  fileURLToPath(new URL("../useLedgerDetail.ts", import.meta.url)),
  "utf-8"
)
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "")
  .replace(/\s\/\/[^\n"']*$/gm, "");

const mounted = code.slice(code.indexOf("onMounted("));

describe("账户详情页首屏旁路非阻断（拆串行 await 链）", () => {
  it("销售机构与账本列表以 void 并行发起，不进 loading 等待", () => {
    expect(mounted).toMatch(/void\s+loadSalesInstitutions\(\)/);
    expect(mounted).toMatch(/void\s+loadLedgersForHeader\(\)/);
  });

  it("阻断链里不得再 await 旁路数据（防回潮）", () => {
    expect(mounted).not.toMatch(/await\s+loadSalesInstitutions\(\)/);
    expect(mounted).not.toMatch(/await\s+getLedgers\(/);
    expect(mounted).not.toMatch(/await\s+loadLedgersForHeader\(\)/);
  });

  it("账本列表取数收敛在旁路函数内，并保留继承态放行", () => {
    const fn = code.slice(
      code.indexOf("async function loadLedgersForHeader()")
    );
    const fnBody = fn.slice(0, fn.indexOf("\n  }"));
    expect(fnBody).toMatch(/await\s+getLedgers\(true\)/);
    expect(fnBody).toMatch(/markLedgersLoaded\(\)/);
    expect(fnBody).toMatch(/catch/); // 失败兜底，不向上抛
  });

  it("内容前置仍是 summary/holdings/portfolio 三者并行，货基收益在其后", () => {
    const normalized = mounted.replace(/\s+/g, " ");
    expect(normalized).toContain(
      "Promise.all([ loadSummary(), loadHoldings(), loadPortfolioContext() ])"
    );
    const allIdx = mounted.indexOf("Promise.all(");
    const moneyIdx = mounted.indexOf("await loadMoneyFundIncome()");
    expect(moneyIdx).toBeGreaterThan(allIdx);
  });

  it("loading 仍只翻一次 false，骨架阈值逻辑不变（不破坏 #3654）", () => {
    expect((mounted.match(/loading\.value\s*=\s*false/g) ?? []).length).toBe(1);
    expect(code).toMatch(/const loading = ref\(true\)/);
    expect(code).toMatch(/showSkeleton\.value = true;\s*\},\s*200\)/);
  });
});
