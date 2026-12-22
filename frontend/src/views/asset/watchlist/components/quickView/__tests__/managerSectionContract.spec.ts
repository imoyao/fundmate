/**
 * 自选速览抽屉「代表作与业绩」区块的源码契约（2026-12-23 三处回归）。
 *
 * 为什么用源码契约而不是挂载渲染：vitest 环境是 node（无 DOM 渲染器），
 * 且这三条都是「改错了也 typecheck / lint 全绿、只有上屏才看得见」的那类
 * （与 `components/ProductDisplay/__tests__/productDisplayBadge.spec.ts` 同一范式）。
 *
 * 1. **任职年化是小数口径**：后端 `fof_tenure_annualized` 是 0.223547 = 22.35%，
 *    少乘 100 会把业绩 22% 的经理显示成 0.22%（用户 2026-12-23 报障）。
 *    唯一换算出口是 `mgrModel.ratePercentText`，本组件不得再手写 `toFixed`。
 * 2. **区块常驻**：经理行没有别的正文，`v-if="loading || hasContent"` 会让抽屉
 *    在「加载中」与「无数据」两种状态下都变成空白一片。
 * 3. **加载态给骨架、无数据给空态**：只留一行「加载中…」会被读成「抽屉坏了」。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const FILE = join(
  process.cwd(),
  "src/views/asset/watchlist/components/quickView/QuickViewManagerSection.vue"
);
const raw = readFileSync(FILE, "utf-8");

/** 剥注释后再判，避免「文档里写了 toFixed」被当成代码（本仓已踩过） */
const code = raw
  .replace(/<!--[\s\S]*?-->/g, "")
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/\/\/.*$/gm, "");

const script = raw.match(/<script setup[\s\S]*?<\/script>/)?.[0] ?? "";
const scriptCode = script
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/\/\/.*$/gm, "");

describe("QuickViewManagerSection · 任职年化口径", () => {
  it("从 mgrModel 引入唯一换算出口 ratePercentText", () => {
    expect(scriptCode).toMatch(
      /import\s*\{[\s\S]*ratePercentText[\s\S]*\}\s*from\s*"@\/views\/product\/components\/mgrSection\/mgrModel"/
    );
  });

  it("模板里的任职年化读 annualizedText（而不是原始小数）", () => {
    expect(code).toContain("{{ annualizedText }}");
  });

  it("不手写百分比拼接：不再有 `${v.toFixed(2)}%` 这类二次口径", () => {
    expect(scriptCode).not.toMatch(/toFixed\(\s*\d+\s*\)\s*%\s*`/);
    expect(scriptCode).not.toMatch(/`\$\{[^}]*toFixed/);
  });

  it("不把「小数当百分数」的本地函数带回来（signedPct 已删）", () => {
    expect(scriptCode).not.toContain("signedPct");
  });
});

describe("QuickViewManagerSection · 加载态与空态", () => {
  it("区块常驻：DrawerSection 上没有 loading/hasContent 的 v-if", () => {
    const openTag = code.match(/<DrawerSection[^>]*>/)?.[0] ?? "";
    expect(openTag).toContain("<DrawerSection");
    expect(openTag).not.toMatch(/v-if="[^"]*(loading|hasContent)/);
  });

  it("加载中给骨架（pd-list 占位行），不是一行「加载中…」", () => {
    expect(code).toMatch(/<dl v-if="loading"[^>]*class="pd-list"/);
    expect(code).not.toContain("加载中…");
  });

  it("三项全空时有空态提示，不让区块凭空消失", () => {
    expect(code).toMatch(/v-else-if="!hasContent"[^>]*class="pd-hint"/);
  });
});
