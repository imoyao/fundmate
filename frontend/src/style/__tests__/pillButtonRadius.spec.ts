import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 全站按钮圆角统一为胶囊（owner 2026-12-25 拍板：取消对账中心局部例外）。
 *
 * 判据钉的是「令牌 → EP 接线 → 设计文档 → 例外清除」这条完整链：
 * 1. `--radius-button` 是按钮形态的唯一圆角来源，取 `--radius-pill`；
 * 2. 输入基线 `--input-radius` 保持 `--radius-sm`，只改按钮不连带把输入框改形；
 * 3. 亮 / 暗两份 Button 表的圆角列都为 `--radius-pill`，杜绝规范与实现分离；
 * 4. 对账中心不再有作用域内按钮圆角覆写，也不再有「局部例外」条款。
 */
const src = (rel: string) =>
  readFileSync(new URL(`../../${rel}`, import.meta.url), "utf8");

const tokens = src("style/design-tokens.css");
const theme = src("style/theme.scss");
const elementPlus = src("style/element-plus.scss");
const design = src("../design.md");
const dark = src("../design.dark.md");
const reconButtonsPath = new URL(
  "../../views/asset/investment/reconcile-workbench/styles/reconButtons.scss",
  import.meta.url
);

/** 取 ### Button 节中含「圆角」列的那张表的圆角值（不扫全文与相邻状态表） */
const buttonTableRadii = (doc: string) => {
  const section = doc.split(/^### Button\s*$/m)[1]?.split(/^####? /m)[0] ?? "";
  const radii: string[] = [];
  let active = false;
  let radiusCol = -1;
  for (const line of section.split("\n")) {
    if (!line.startsWith("|") || /^\|\s*[-:]+/.test(line)) continue;
    const cells = line.split("|").map(c => c.trim());
    if (["变体", "状态", "属性"].includes(cells[1])) {
      active = cells[1] === "变体" && cells.includes("圆角");
      radiusCol = active ? cells.indexOf("圆角") : -1;
      continue;
    }
    if (active && radiusCol > 0) {
      radii.push((cells[radiusCol] ?? "").replace(/`/g, ""));
    }
  }
  return radii;
};

describe("全站按钮胶囊统一", () => {
  it("按钮令牌取胶囊，且在 .el-button 自身就地覆盖 EP 基座变量", () => {
    expect(tokens).toMatch(/--radius-button:\s*var\(--radius-pill\);/);
    expect(theme).toMatch(
      /\.el-button\s*\{[^}]*--el-border-radius-base:\s*var\(--radius-button\)/
    );
    expect(theme).toMatch(/\.el-button--small\s*\{[^}]*--radius-button/);
    expect(theme).toMatch(
      /\.el-tag\s*\{[^}]*--el-tag-border-radius:\s*var\(--radius-pill\)/
    );
  });

  it("两个圆角作用域相互独立：全局基座仍是控件 6px，不被按钮胶囊带成 9999px", () => {
    const rootBlock = theme.split(":root {")[1]?.split(/\n\}/)[0] ?? "";
    expect(rootBlock).toMatch(/--el-border-radius-base:\s*var\(--radius-sm\)/);
    // 按钮胶囊只能写在 .el-button 块内，不得写回全局基座（否则 el-dialog 又被拉成椭圆）
    expect(rootBlock).not.toMatch(
      /--el-border-radius-base:\s*var\(--radius-button\)/
    );
  });

  it("输入框基线仍为 6px，不被按钮改形连带", () => {
    expect(elementPlus).toMatch(/--input-radius:\s*var\(--radius-sm\);/);
  });

  it("亮 / 暗设计规范的 Button 表圆角列全部为胶囊", () => {
    for (const doc of [design, dark]) {
      const radii = buttonTableRadii(doc);
      expect(radii.length).toBeGreaterThanOrEqual(6);
      expect(radii.every(r => r === "--radius-pill")).toBe(true);
    }
  });

  it("对账中心局部例外已删除，无作用域按钮圆角覆写", () => {
    expect(existsSync(reconButtonsPath)).toBe(false);
    expect(design).not.toContain("对账中心作用域内的局部例外");
    expect(design).not.toContain("不改全站 6px 按钮圆角");
  });
});
