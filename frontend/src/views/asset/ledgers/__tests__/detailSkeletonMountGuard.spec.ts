/**
 * 账户详情页「骨架/内容切换」守卫：内容区只许挂载一次，禁止被骨架阈值二次重挂。
 *
 * 背景（真机 Edge 抓取，ledger_id=13）：
 * 详情页 6 个重接口里 cash-flow / cleared-cycles / benchmark-excess 各请求 **2 次**，
 * 两批间隔约 4s。根因不是路由重导航（同文档、无 reload、无 pushState），而是
 * detail.vue 用 `v-if="loading && showSkeleton"` / `v-else` 切换整块内容：
 *
 *   - loading 初值 true、showSkeleton 初值 false（useLedgerDetail.ts）
 *   - onMounted 起 200ms 定时器才把 showSkeleton 置 true
 *   - 于是 v-if 条件经历 false → true → false 三次翻转，`:else` 内容区被
 *     「先挂载（发第一批请求）→ 销毁 → loading 结束再挂载（发第二批）」
 *
 * 真机证据：`.account-detail__body` 节点被创建 2 次（3357ms / 5722ms），
 * 第一批重接口 3581ms 紧跟首次挂载，第二批 6739ms 紧跟二次挂载。
 *
 * 修法：内容块的挂载条件改为只依赖 `loading`（true→false 只翻一次），
 * 与 200ms 的骨架阈值解耦。骨架仍在 loading && showSkeleton 时显示，
 * 但它的翻转不再卸载内容区。
 *
 * 判据纪律：本仓 vitest 跑 node 环境、不挂载组件（见同目录其它 *Guard.spec.ts），
 * 故断言模板绑定结构。只断言「出现过 !loading」会被注释喂假绿，故用正则要求
 * 真正的内容块开标签绑定 v-if="!loading"，并显式禁止 v-else 与 showSkeleton 参与内容区条件。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const detail = read("../detail.vue");
const detailComposable = read("../../../../composables/useLedgerDetail.ts");

/**
 * 只取模板段并剥离 HTML 注释：
 * - 排除 <script> 里对 loading / showSkeleton 的引用喂假绿；
 * - 排除注释里解释「v-else」「v-if="!loading"」等字样的喂假绿
 *   （detail.vue 的修复注释本身就会提到这两个词）。
 */
const template = detail
  .slice(0, detail.indexOf("<script"))
  .replace(/<!--[\s\S]*?-->/g, "");

describe("账户详情页骨架/内容挂载（重复请求回归）", () => {
  it("骨架仍由 loading && showSkeleton 控制（保留 200ms 防闪屏阈值）", () => {
    expect(template).toMatch(
      /<PageSkeleton\b[\s\S]{0,120}?v-if="loading && showSkeleton"/
    );
  });

  it("内容块由 !loading 单独控制，不是骨架的 v-else", () => {
    // 关键判据：内容块开标签必须绑定 v-if="!loading"。
    expect(template).toMatch(/<template\s+v-if="!loading">/);
    // 退化形态一：内容块退回 v-else（原始 bug：showSkeleton 翻转会重挂内容）
    expect(template).not.toMatch(
      /<PageSkeleton[\s\S]{0,200}?<\/PageSkeleton>\s*<template\s+v-else/
    );
    expect(template).not.toMatch(/v-else>\s*<PageNav\b/);
  });

  it("内容区挂载条件不得掺入 showSkeleton（阈值翻转只管骨架，不许卸载内容）", () => {
    // showSkeleton 在骨架自己的 v-if 里是合法的；这里只针对内容块开标签：
    // 任何让 showSkeleton 参与内容区渲染的条件都会让它随阈值翻转二次挂载。
    const contentTag = template.match(/<template\s+v-if="[^"]*"\s*>/g) ?? [];
    expect(contentTag.length).toBeGreaterThan(0);
    for (const tag of contentTag) {
      expect(tag, `内容块条件不得含 showSkeleton：${tag}`).not.toContain(
        "showSkeleton"
      );
    }
  });

  it("composable 保留 200ms 阈值语义：loading 初值 true、showSkeleton 初值 false、定时器置真", () => {
    // 修法只动模板挂载条件，不动阈值逻辑；这些断言防止「为修重复请求把骨架阈值删掉」。
    expect(detailComposable).toMatch(/const loading = ref\(true\)/);
    expect(detailComposable).toMatch(/const showSkeleton = ref\(false\)/);
    expect(detailComposable).toMatch(
      /showSkeleton\.value = true;\s*\},\s*200\)/
    );
    expect(detailComposable).toMatch(/showSkeleton\.value = false;/);
  });
});
