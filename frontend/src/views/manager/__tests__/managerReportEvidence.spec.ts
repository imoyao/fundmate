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
const returnCaliberSource = read("../components/ReportReturnCaliber.vue");
const evidenceDeepSource = read("../components/ReportEvidenceDeep.vue");
const allEvidenceSource =
  evidenceSource +
  holderProfitSource +
  returnCaliberSource +
  evidenceDeepSource;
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

  it("P6-1 补源：经理自持区间不折算占比，资金加权与时间加权分列", () => {
    expect(holderProfitSource).toContain("基金经理自持仅按万份区间披露");
    expect(helperSource).toContain("基金经理自持区间");
    expect(helperSource).toContain("过去一年盈利投资者占比");
    expect(evidenceTypesSource).toContain("manager_holding?: {");
    expect(evidenceTypesSource).toContain(
      "weighted_avg_nav_profit_rate?: number | null"
    );
    expect(evidenceTypesSource).toContain("scale_decomposition?:");
  });

  it("P6-2 收益口径：基金层面资金加权与用户账户 XIRR 为两块独立卡片，口径说明分开", () => {
    expect(returnCaliberSource).toContain(
      'data-evidence="fund_return_caliber"'
    );
    expect(returnCaliberSource).toContain(
      'data-evidence="account_return_caliber"'
    );
    expect(returnCaliberSource).toContain("基金持有人整体");
    expect(returnCaliberSource).toContain("本家庭账户");
    expect(returnCaliberSource).toContain("不以 0 冒充");
    expect(evidenceSource).toContain("<ReportReturnCaliber");
    expect(evidenceTypesSource).toContain(
      "export interface EvidenceFundReturnCaliber"
    );
    expect(evidenceTypesSource).toContain(
      "export interface EvidenceAccountReturnCaliber"
    );
    expect(evidenceTypesSource).toContain(
      "account_return_caliber?: EvidenceAccountReturnCaliber"
    );
    expect(deepTypesSource).toContain("extends ManagerEvidenceBundle");
    const backendDeep = read(
      "../../../../../backend/app/services/manager/manager_report_html_evidence_deep.py"
    );
    expect(backendDeep).toContain("⑧ 基金层面收益口径");
    expect(backendDeep).toContain("⑨ 用户账户 XIRR");
  });

  it("P6-2 四块证据：矩阵 / 言行判定 / 持仓分层与后端事实键同步", () => {
    expect(evidenceSource).toContain("<ReportEvidenceDeep");
    expect(evidenceDeepSource).toContain('data-evidence="product_matrix"');
    expect(evidenceDeepSource).toContain('data-evidence="say_do_verdicts"');
    expect(evidenceDeepSource).toContain('data-evidence="holding_layers"');
    expect(evidenceDeepSource).toContain("A/C 份额按独立代码列示、不合并");
    expect(evidenceDeepSource).toContain("报告有数字正文未解释");
    expect(evidenceDeepSource).toContain("疑似打新碎股");
    expect(evidenceTypesSource).toContain(
      "product_matrix?: EvidenceProductMatrix"
    );
    expect(evidenceTypesSource).toContain(
      "say_do_verdicts?: EvidenceSayDoVerdicts"
    );
    expect(evidenceTypesSource).toContain(
      "holding_layers?: EvidenceHoldingLayers"
    );
    const factDim = read(
      "../../../../../backend/app/services/manager/manager_fact_dimensions.py"
    );
    for (const key of [
      "product_matrix",
      "fund_return_caliber",
      "say_do_verdicts",
      "holding_layers"
    ]) {
      expect(factDim).toContain(key);
    }
    const account = read(
      "../../../../../backend/app/services/manager/manager_evidence_account.py"
    );
    expect(account).toContain("attach_account_return");
    expect(account).toContain("不写 `manager_analysis_cache`");
  });

  it("持有人收益差额与超额形态卡在 Vue、单文件 HTML 与类型三处同步", () => {
    expect(returnCaliberSource).toContain("holder_return_gap_pp");
    expect(returnCaliberSource).toContain("holder_return_gap_interpretation");
    expect(evidenceTypesSource).toContain(
      "holder_return_gap_pp?: number | null"
    );
    expect(evidenceTypesSource).toContain(
      "export interface ManagerExcessShape"
    );
    const htmlDeep = read(
      "../../../../../backend/app/services/manager/manager_report_html_evidence_deep.py"
    );
    const htmlShape = read(
      "../../../../../backend/app/services/manager/manager_report_html_excess_shape.py"
    );
    expect(htmlDeep).toContain("holder_return_gap_pp");
    expect(htmlShape).toContain("top5_share_pct");
    expect(backendHtmlSource).toContain("render_excess_shape_block");
    const analysis = read("../components/ReportAnalysisContent.vue");
    expect(analysis).toContain(
      '<ReportExcessShape :shape="report.excess_shape" />'
    );
  });
});
