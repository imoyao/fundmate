import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * P4 证据核对页契约（#4177）：Vue 在线页与单文件 HTML 同六维度、同缺失语义。
 * 只读源码断言，不渲染 DOM；数值口径唯一真相源仍是后端事实层。
 */
const read = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");
const evidenceSource = read("../components/ReportEvidenceContent.vue");
const holderProfitSource = read("../components/ReportHolderProfit.vue");
const allEvidenceSource = evidenceSource + holderProfitSource;
const helperSource = read("../composables/useManagerReportEvidence.ts");
const backendHtmlSource = read(
  "../../../../../backend/app/services/manager/manager_report_html.py"
);
const deepTypesSource = read("../../../api/products/managerDeep.ts");
const evidenceTypesSource = read("../../../api/products/managerEvidence.ts");

describe("P4 证据核对页", () => {
  it("六维度按固定顺序渲染，且与单文件 HTML 共用 nav-evidence 页签", () => {
    expect(backendHtmlSource).toContain("('nav-evidence', '证据核对')");
    expect(evidenceSource).toContain('data-evidence="holdings_detail"');
    expect(evidenceSource).toContain('data-evidence="scale_capacity"');
    expect(allEvidenceSource).toContain('data-evidence="holder_structure"');
    expect(allEvidenceSource).toContain('data-evidence="profit_fees"');
    expect(evidenceSource).toContain('data-evidence="peer_quantiles"');
    expect(evidenceSource).toContain('data-evidence="evidence_anchors"');
  });

  it("缺失显式留空，不填 0、不估算；费率快照与实际计提不混用", () => {
    expect(evidenceSource).toContain("不以 0 或估算值补齐");
    expect(allEvidenceSource).toContain("均为空");
    expect(allEvidenceSource).toContain(
      "仅展示费率快照，不等同本期实际计提金额"
    );
    expect(evidenceSource).toContain("只给数值不做好坏染色");
    expect(evidenceSource).toContain("引句已定位");
  });

  it("coverage 徽标与前端类型覆盖三档", () => {
    expect(helperSource).toContain('"可核对"');
    expect(helperSource).toContain('"部分可核对"');
    expect(helperSource).toContain('"无数据"');
    expect(evidenceTypesSource).toContain(
      'export type EvidenceCoverage = "available" | "partial" | "unavailable"'
    );
    expect(deepTypesSource).toContain(
      "holdings_detail?: EvidenceHoldingsDetail"
    );
  });

  it("P5-2 补源：利润表、本期实际计提与年化费率快照分口径列示", () => {
    expect(holderProfitSource).toContain("本期实际计提");
    expect(holderProfitSource).toContain(
      "利润表、本期实际计提与年化费率快照分口径列示"
    );
    expect(helperSource).toContain("export function holderRows");
    expect(helperSource).toContain("export function profitRows");
    expect(evidenceTypesSource).toContain("actual_fees?: {");
  });
});
