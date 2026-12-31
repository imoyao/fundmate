/**
 * 账外类现金流水逐笔管理（#4261）的接线判据。
 *
 * 只钉接线：端点尾斜杠、弹窗挂载点、已归置行不可编辑/删除、
 * 嵌套弹窗必须 append-to-body（抽屉/父弹窗里 opacity 合成问题）。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const api = read("../../../../api/summary.ts");
const card = read("../components/LedgerCashLikeCard.vue");
const dialog = read("../components/CashLikeFlowManageDialog.vue");
const formDialog = read("../components/CashLikeFlowFormDialog.vue");

describe("类现金流水逐笔管理（#4261）", () => {
  it("端点均为尾斜杠，且覆盖列表 / 补录 / 编辑 / 删除", () => {
    expect(api).toContain('BASE_URL + "cash-like/flows/"');
    expect(api).toContain("`${BASE_URL}cash-like/flows/${id}/`");
    expect(api).toContain("listCashLikeFlows");
    expect(api).toContain("createCashLikeFlow");
    expect(api).toContain("updateCashLikeFlow");
    expect(api).toContain("deleteCashLikeFlow");
  });

  it("账户类现金卡挂出「管理流水」入口与弹窗宿主", () => {
    expect(card).toContain("<CashLikeFlowManageDialog");
    expect(card).toContain("管理流水");
    expect(card).toContain(
      'import CashLikeFlowManageDialog from "./CashLikeFlowManageDialog.vue"'
    );
  });

  it("已归置行禁止编辑与删除（须先在对账页撤销归置）", () => {
    expect(dialog).toContain(':disabled="row.covered"');
    expect(dialog).toContain("已归置");
  });

  it("表单弹窗嵌套在列表弹窗内，必须 append-to-body", () => {
    expect(dialog).toContain("<CashLikeFlowFormDialog");
    expect(formDialog).toMatch(/<el-dialog[\s\S]*append-to-body/);
  });

  it("不出现 any 断言", () => {
    expect(dialog).not.toMatch(/:\s*any\b/);
    expect(dialog).not.toMatch(/as any\b/);
    expect(formDialog).not.toMatch(/:\s*any\b/);
    expect(formDialog).not.toMatch(/as any\b/);
  });
});
