import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 首屏「导入交割单」不新起一行守卫（2026-12-21 一致性改造 §6.4）。
 *
 * 原实现把导入文字链塞进独立的 __shortcuts 块 + margin-top，
 * 一个次级操作独占一行。web 右侧放得下且更顺手——改为并入 __main 同行，
 * 窄屏交给 flex-wrap 自然折（design.md:432-436「别用结构性 hack 代替声明式自适应」）。
 */
const source = readFileSync(
  new URL("../ReconActionHero.vue", import.meta.url),
  "utf8"
);

describe("导入交割单同行（不独占一行）", () => {
  it("不再有独立的 __shortcuts 块", () => {
    expect(source).not.toContain('class="recon-action-hero__shortcuts"');
    expect(source).not.toContain(".recon-action-hero__shortcuts {");
  });

  it("导入文字链在 __main 内，且无 margin-top 强制换行", () => {
    const mainBlock = source.slice(
      source.indexOf('class="recon-action-hero__main"'),
      source.indexOf('class="recon-action-hero__judge"')
    );
    expect(mainBlock).toContain("recon-action-hero__shortcut");
    expect(source).not.toContain(
      "margin-top: var(--space-2);\n}\n\n.recon-action-hero__shortcut,"
    );
  });

  it("导入入口不重复：全空态主 CTA 已是导入时不显示文字链", () => {
    expect(source).toContain('v-if="readyCount > 0 || judgeCount > 0"');
  });
});
