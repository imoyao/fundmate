/**
 * 「匹配抽屉补码后当场二次判重」的源码契约（2026-12-16）。
 *
 * 背景：理财通导入在「匹配产品代码」抽屉里把无码行补上 symbol/type——
 * 这两个字段正是后端判重的身份键。但 bindRows → onMatchComplete 只刷新
 * 表格 / 勾选 / 草稿，漏了判重：新补出来的重复行仍显示成可导入，用户点
 * 「确认导入」才在落库前复核被静默剔除，白忙一场。
 *
 * 修复把已有的 `refreshDedup` 接到 onMatchComplete，并做尾部防抖合并
 * 抽屉连发的 match-complete。useImportWizard 是 2700 行的编排 composable，
 * 整体单测成本极高，故按仓库既有惯例（见 hashStale.spec.ts）用源码契约
 * 断言：行为层保证判重函数本身正确，这里挡住「接线被删」这一类回归。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

/** 剥掉注释——注释里解释「为什么要防抖」会出现同名 token，须先剔除 */
function codeOnly(src: string): string {
  return src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "");
}

/** 取某函数体：从 `function 名字(` 起，到下一个顶层 function/const 声明前 */
function bodyOf(src: string, fnName: string): string {
  const start = src.search(new RegExp(`function\\s+${fnName}\\s*\\(`));
  if (start < 0) return "";
  const rest = src.slice(start);
  const end = rest.search(/\n\s{2}(?:async\s+)?function\s|\n\s{2}const\s/);
  return end < 0 ? rest : rest.slice(0, end);
}

const wizard = codeOnly(read("../useImportWizard.ts"));

describe("匹配抽屉补码后二次判重（2026-12-16）", () => {
  it("onMatchComplete 必须触发判重刷新", () => {
    const body = bodyOf(wizard, "onMatchComplete");
    expect(body).toContain("refreshDedupSoon(");
  });

  it("refreshDedupSoon 走尾部防抖，避免连发 match-complete 造成请求/提示轰炸", () => {
    const body = bodyOf(wizard, "refreshDedupSoon");
    expect(body).toContain("clearTimeout(");
    expect(body).toContain("setTimeout(");
    expect(body).toContain("refreshDedup(");
  });

  it("判重完成后补一次草稿落盘，草稿不残留判重前的勾选状态", () => {
    const body = bodyOf(wizard, "refreshDedupSoon");
    expect(body).toContain("flushDraftSoon(");
  });
});
