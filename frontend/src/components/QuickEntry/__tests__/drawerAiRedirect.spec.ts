/**
 * 「记一笔」抽屉的 AI 识别出口：跳**导入向导**，不在抽屉上叠宽弹窗。
 *
 * 2026-12-08 二次修订：#3503 曾把落点改成对账中心（`?recognize=1` 自动开弹窗），
 * 但那只是把弹窗从「480px 抽屉之上」搬到「对账中心之上」——弱核对（只读表）和
 * 「确认入库」的捷径都还在。现在 AI 识别是导入向导 Step 1 的一种输入方式，
 * 抽屉直接跳过去，对账中心不再有 AI 弹窗、也不再有原地 commit。
 *
 * 判据用源码契约而非渲染：改动形态是「handler 的 router.push 目标」+
 * 「各页读哪个 query」，渲染测试要挂 Element Plus drawer + 路由，成本高且脆弱；
 * 直接查这几处源码能把「退回内嵌弹窗 / 退回对账中心」两种回归都钉住。
 * 断言前剥注释，避免注释里写旧实现造成假红/假绿。
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

function codeOnly(src: string): string {
  return src
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

const DRAWER = "../TransactionDrawer.vue";
const WORKBENCH_ACTIONS =
  "../../../views/asset/investment/reconcile-workbench/composables/useWorkbenchActions.ts";
const IMPORT_WIZARD =
  "../../../views/asset/investment/import/composables/useImportWizard.ts";

describe("记一笔抽屉 AI 识别出口", () => {
  it("抽屉按钮走 goToAiRecognize，不再打开内嵌弹窗", () => {
    const src = codeOnly(read(DRAWER));
    expect(src).toContain('@click="goToAiRecognize"');
    expect(src).not.toContain("openRecognizer");
    expect(src).not.toContain("recognizerVisible");
    expect(src).not.toContain("RecognizerImportModal");
  });

  it("跳转目标是导入向导，带 ai=1 直达 Step 1 的 AI 档", () => {
    const src = codeOnly(read(DRAWER));
    expect(src).toContain('router.push({ name: "InvestmentImport"');
    expect(src).toContain('ai: "1"');
    // 不得退回对账中心（#3503 的错误落点）
    expect(src).not.toContain("ReconcileWorkbench");
  });

  it("跳转前先关抽屉触发未保存守卫，不绕过 setter", () => {
    const src = codeOnly(read(DRAWER));
    const fn = src.slice(src.indexOf("function goToAiRecognize"));
    expect(fn).toContain("visible.value = false");
    // 守卫必须在 push 之前
    expect(fn.indexOf("visible.value = false")).toBeLessThan(
      fn.indexOf("router.push")
    );
  });

  it("导入向导读 ai=1 预置 AI 档", () => {
    const src = codeOnly(read(IMPORT_WIZARD));
    expect(src).toContain('route.query.ai === "1"');
    expect(src).toContain('importSource.value = "ai-image"');
  });

  it("对账中心不再有 AI 弹窗与 recognize=1 入站寻址", () => {
    const src = codeOnly(read(WORKBENCH_ACTIONS));
    expect(src).not.toContain("recognizerVisible");
    expect(src).not.toContain("route.query.recognize");
  });
});
