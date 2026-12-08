/**
 * 「记一笔」抽屉的 AI 识别出口：跳对账中心完整页，不再在抽屉上叠宽弹窗。
 *
 * 判据用源码契约而非渲染：改动形态是「handler 从打开弹窗变成 router.push」+
 * 「工作台读 query 自动开弹窗」，渲染测试要挂 Element Plus drawer + 路由，
 * 成本高且脆弱；直接查这两处源码能把「退回内嵌弹窗」的回归钉住。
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

describe("记一笔抽屉 AI 识别改为跳完整页", () => {
  it("抽屉按钮走 goToAiRecognize，不再打开内嵌弹窗", () => {
    const src = codeOnly(read(DRAWER));
    expect(src).toContain("@click=\"goToAiRecognize\"");
    expect(src).not.toContain("openRecognizer");
    expect(src).not.toContain("recognizerVisible");
    expect(src).not.toContain("RecognizerImportModal");
  });

  it("跳转目标是 ReconcileWorkbench，带 recognize=1 入站参数", () => {
    const src = codeOnly(read(DRAWER));
    expect(src).toContain("router.push({ name: \"ReconcileWorkbench\"");
    expect(src).toContain("recognize: \"1\"");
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

  it("工作台读 recognize=1 自动打开识别弹窗（入站寻址）", () => {
    const src = codeOnly(read(WORKBENCH_ACTIONS));
    expect(src).toContain("route.query.recognize === \"1\"");
    expect(src).toContain("recognizerVisible.value = true");
  });
});
