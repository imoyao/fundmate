/**
 * OverflowChips · 标签 chip 不得退化成正圆（2026-12-23 回归）。
 *
 * 症状：自选产品列（固定 232px）里的标签被压成 ≈18px 的正圆，文字被裁掉。
 *
 * 根因链（两处叠加，缺一不可）：
 * 1. #1864 用本组件替换了手写 `.tag-chip`；旧规则在
 *    `views/asset/watchlist/columnRenderers.css` 里有 `min-width: 40px`，
 *    注释原文就是「radius-pill 在宽≈高（18px）时退化成正圆」——新组件把它丢了；
 * 2. 同一元信息行里「＋ 标签 / ＋ 备注」两个入口 `opacity: 0` 但照样参与 flex，
 *    合计约 100px；隐藏态不占位由 `columnRenderers.css` 负责（另一条契约）。
 *
 * 本文件钉①：`.overflow-chip` 保底宽度 + 不可压缩；`+N` 徽记仍归零。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const FILE = join(
  process.cwd(),
  "src/components/ProductDisplay/OverflowChips.vue"
);
const raw = readFileSync(FILE, "utf-8");

/** 取某个选择器在 <style> 里的声明块（先剥注释，避免模板注释里的同名文本命中） */
function ruleBlock(selector: string): string {
  const css = raw
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "");
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(
    new RegExp(`(^|\\n)${escaped}\\s*\\{([^}]*)\\}`, "m")
  );
  return match?.[2] ?? "";
}

describe("OverflowChips · chip 形态契约", () => {
  it("chip 保底宽度 ≥ 40px（一两字短标签保住椭圆）", () => {
    const block = ruleBlock(".overflow-chip");
    expect(block).toMatch(/min-width:\s*(4[0-9]|[5-9][0-9]|\d{3,})px/);
  });

  it("chip 不可被压缩（flex: 0 0 auto），否则窄列下仍会被挤成圆", () => {
    expect(ruleBlock(".overflow-chip")).toMatch(/flex:\s*0\s+0\s+auto/);
  });

  it("仍是 pill + 内部省略，不靠换行兜底", () => {
    const block = ruleBlock(".overflow-chip");
    expect(block).toContain("border-radius: var(--radius-pill)");
    expect(block).toContain("text-overflow: ellipsis");
    expect(block).toContain("white-space: nowrap");
  });

  it("+N 徽记不受保底宽度影响（它是计数不是标签）", () => {
    expect(ruleBlock(".overflow-chip--more")).toMatch(/min-width:\s*0/);
    // 必须出现在基础规则之后，否则同 specificity 下覆盖不住
    expect(raw.indexOf(".overflow-chip--more")).toBeGreaterThan(
      raw.indexOf(".overflow-chip {")
    );
  });
});
