/**
 * PnlCalendar 高度契约守卫（2026-12-07，账户详情页「日历卡被拉成整列高」回归）。
 *
 * 事故：`2026-12-07` 账户详情页重排把 `PnlCalendar` 从 `LedgerDetailOverview`
 * 内部提到了页面壳 `.account-detail__main` 下面——中间那层包 div 一去掉，
 * 组件的 `height: 100%` 就解析成了**整列高度**：1440 实测自然高 348px 的卡
 * 被拉成 1668px，并溢出主列 648px。
 *
 * 机理（不是宿主的错）：百分比高度解析的是「包含块的确定高度」，而**被拉伸的
 * flex 项在规范里就算确定高度**。`.account-detail__main` 正是 `display: flex`
 * 容器里的 `flex: 1` 拉伸项 ⇒ 只要组件保留基础类的 `height: 100%`，任何一个
 * 把它直接挂在 flex 列上的宿主都会重演。
 *
 * 故契约固定为：**基础类不带任何高度**，「填满宿主」是显式选择（`.pnl-calendar--fill`
 * + `fill` prop），只有真的锁了固定高的宿主（资产总览右卡 280px）才开。
 *
 * 为什么用源码断言而不是挂载组件：本仓 vitest 跑在 node 环境、不做真实布局，
 * 百分比高度解析这类几何行为在 jsdom 里根本不会发生（jsdom 没有 layout engine）。
 * 判据只能钉在「源码里的规则归属」这一层，几何本身由 e2e / 真机走查兜。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const src = readFileSync(
  fileURLToPath(new URL("../index.vue", import.meta.url)),
  "utf-8"
);

/** 去掉注释：注释里写着「height: 100% 会解析成整列高度」是在解释历史，不是规则。 */
const stripComments = (text: string) =>
  text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/<!--[\s\S]*?-->/g, "");

const code = stripComments(src);

/** 取某个选择器的声明块正文（选择器名后必须紧跟 `{`，避免 `.pnl-calendar` 吞掉 `__body`）。 */
function blockOf(selector: string): string {
  const re = new RegExp(
    `${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\{([^}]*)\\}`
  );
  const m = code.match(re);
  expect(m, `找不到选择器 ${selector} 的样式块`).not.toBeNull();
  return m![1];
}

describe("PnlCalendar 高度契约", () => {
  it("基础类不许带高度：`height: 100%` 会让拉伸的 flex 列把卡拉成整列高", () => {
    const base = blockOf(".pnl-calendar");
    expect(base).not.toMatch(/(^|[\s;])height\s*:/);
    expect(base).not.toMatch(/min-height\s*:/);
  });

  it("填满是显式选择：`.pnl-calendar--fill` 才允许 100%", () => {
    expect(blockOf(".pnl-calendar--fill")).toMatch(/height\s*:\s*100%/);
  });

  it("修饰类真的接上了 prop（不是只写了 CSS 没人用）", () => {
    // 根元素必须按 fill 绑修饰类；写成常量 class 就等于「永远填」或「永远不填」
    expect(code).toMatch(/:class="\{\s*'pnl-calendar--fill':\s*fill\s*\}"/);
    // 默认必须是 false：默认 true 会把账户详情页的坑原样还回去
    expect(code).toMatch(/fill\?:\s*boolean/);
    expect(code).toMatch(/fill:\s*false/);
  });
});
