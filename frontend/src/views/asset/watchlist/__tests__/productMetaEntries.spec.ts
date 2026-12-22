/**
 * 自选产品列元信息行 · 「＋ 标签 / ＋ 备注」隐藏态不占位（2026-12-23）。
 *
 * 产品列固定 232px（`columnDefs.ts` 的 product `width: 232`，`columnBudget.spec.ts` 守预算）。
 * 行内第二行同时放：类型标签（flex-shrink: 0）、标签 chips、两个行内入口。
 * 两个入口原先即便 `opacity: 0` 也各自占着 ~50px —— 它们把 chips 挤到 ≈18px，
 * pill 退化成圆形、标签文字被裁掉（用户 2026-12-23 截图）。
 *
 * 契约：隐藏态 `width: 0`（不参与占位），悬停 / 键盘聚焦 / 触摸设备下展开为
 * `width: auto` + 原 padding 与描边。让位方是 chips 容器（可收缩 + overflow hidden），
 * **不是**把 chip 重新压小。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const FILE = join(
  process.cwd(),
  "src/views/asset/watchlist/columnRenderers.css"
);
const raw = readFileSync(FILE, "utf-8");
const css = raw.replace(/\/\*[\s\S]*?\*\//g, "");

/**
 * 取一条选择器对应的声明块。
 *
 * ⚠️ 匹配锚定「行首 + 缩进」：`/width:\s*0;/` 这类宽松写法会被同块里的
 * `border-width: 0;` 命中，判据当场失效（2026-12-23 探针 MISSED 的成因）。
 */
function ruleBlock(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const direct = css.match(
    new RegExp(`(^|\\n)\\s*${escaped}[^{]*\\{([^}]*)\\}`, "m")
  );
  return direct?.[2] ?? "";
}

const addTag = ruleBlock(".el-table .add-tag-btn");
const addNote = ruleBlock(".el-table .add-note-btn:not(.has-note)");

describe("元信息行入口 · 隐藏态不占位", () => {
  it.each([
    ["＋ 标签", addTag],
    ["＋ 备注（空态）", addNote]
  ])("%s 隐藏态宽度归零", (_label, block) => {
    expect(block).toMatch(/\n\s*width:\s*0;/);
    expect(block).toMatch(/\n\s*border-width:\s*0;/);
  });

  it("悬停 / 聚焦时展开到自然宽度（可发现、可点）", () => {
    for (const sel of [
      ".el-table .is-row-hovered .add-tag-btn",
      ".el-table .is-row-hovered .add-note-btn:not(.has-note)"
    ]) {
      const block = ruleBlock(sel);
      expect(block, `${sel} 必须展开`).toMatch(/\n\s*width:\s*auto/);
    }
  });

  it("触摸设备（无 hover）保持展开，不把入口藏死", () => {
    // 取「@media (hover: none)」到下一个 @media（或文件尾）之间的片段：
    // 按 `\n}` 截断会在第一个规则块处提前收尾，实测踩过
    const start = css.indexOf("@media (hover: none)");
    expect(start).toBeGreaterThan(-1);
    const rest = css.slice(start);
    const next = rest.indexOf("@media", 10);
    const media = next === -1 ? rest : rest.slice(0, next);
    expect(media).toContain(".add-tag-btn");
    expect(media).toContain(".add-note-btn");
    expect(media).toMatch(/\n\s*width:\s*auto/);
  });
});
