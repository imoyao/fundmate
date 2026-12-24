/**
 * #3869：自选页「记一笔」常驻按钮接线守卫。
 *
 * 三件事必须同时成立，否则要么入口失效、要么「两个打架」：
 * 1. 按钮复用现有 head-secondary-btn 样式类（不新写一套样式）；
 * 2. 按钮 → 页面 → emitter → layout 的打开函数链条完整；
 * 3. 三条入口（FAB / N 快捷键 / 新按钮）共用同一个 openQuickEntry（set true 非 toggle），
 *    且快捷键仍保留 hasOpenOverlay 守卫。
 *
 * 用源码文本断言而非挂载：这几处是跨文件接线（layout ↔ 页面 ↔ 子组件），
 * 挂载需要 mock 掉半应用，等于把要验证的链路挖掉。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

function src(rel: string): string {
  return readFileSync(resolve(__dirname, "../../../../..", rel), "utf8");
}

const head = src(
  "src/views/asset/watchlist/components/WatchlistHeadPrimary.vue"
);
const actions = src(
  "src/views/asset/watchlist/components/WatchlistHeadActions.vue"
);
const page = src("src/views/asset/watchlist/index.vue");
const layout = src("src/layout/index.vue");
const mitt = src("src/utils/mitt.ts");

describe("#3869 自选页记一笔常驻入口", () => {
  it("按钮复用现有次级按钮样式类，没有新写样式块", () => {
    // 图标「记一笔」按钮与「提醒中心」「管理」同款：plain + head-secondary-btn
    expect(actions).toMatch(
      /aria-label="记一笔"[\s\S]{0,80}emit\('open-quick-entry'\)/
    );
    expect(actions).toContain('class="head-secondary-btn"');
    expect(actions).toContain('icon="ep:edit-pen"');
    // 文本 >记一笔< 可见（不是纯图标，符合 owner「不点击谁能知道是按钮」的反馈）
    expect(actions).toMatch(
      /IconifyIconOffline[^>]*ep:edit-pen[^>]*\/>\s*记一笔/
    );
  });

  it("转发链完整：子组件 emit → 页面 emitter.emit → emitter 事件类型存在", () => {
    expect(head).toContain('(e: "open-quick-entry"): void');
    expect(page).toContain(
      "@open-quick-entry=\"emitter.emit('open-quick-entry')\""
    );
    expect(page).toContain('from "@/utils/mitt"');
    expect(mitt).toContain('"open-quick-entry": undefined');
  });

  it("三条入口共用 openQuickEntry（set true 非 toggle），抽屉已开不打架", () => {
    // layout 里 FAB、快捷键、emitter 监听都指向同一个函数
    expect(layout).toContain('@open="openQuickEntry"');
    expect(layout).toContain(
      "useQuickEntryHotkey(openQuickEntry, isGlobalFabHidden)"
    );
    expect(layout).toContain('emitter.on("open-quick-entry", openQuickEntry)');
    // 函数体是 set true，不是 toggle（重复触发不会关闭已开的抽屉）
    const from = layout.indexOf("function openQuickEntry()");
    expect(from).toBeGreaterThan(-1);
    const body = layout.slice(from, layout.indexOf("}", from) + 1);
    expect(body).toContain("showTransactionDrawer.value = true");
    expect(body).not.toContain("!showTransactionDrawer");
    // 卸载时清理监听
    expect(layout).toContain('emitter.off("open-quick-entry", openQuickEntry)');
  });

  it("快捷键守卫未被破坏：抽屉开着时 hasOpenOverlay 仍不抢键", () => {
    const hotkey = src("src/composables/useQuickEntryHotkey.ts");
    expect(hotkey).toContain("hasOpenOverlay()");
    expect(hotkey).toContain("if (hasOpenOverlay()) return");
  });
});
