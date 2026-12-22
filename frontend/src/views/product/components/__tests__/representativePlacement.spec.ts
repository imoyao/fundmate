/**
 * 代表作展示位置纠偏（owner 2026-12-22）——源码守卫。
 *
 * 背景：2026-12-21 的提交把经理详情页标题「代表作」三字删了、只在 hover 里留术语；
 * 用户纠偏「这个代表作三个字要啊，我说的是基金资料里面那一块莫名其妙」——
 * 即：经理详情页要显示标题三字，而基金资料页跟在经理名后的小标整块去掉。
 *
 * 两条都是「改回去也不会有人发现」的形态，钉成可执行判据：
 * 1. 经理详情页 ManagerRepresentative.vue 标题含「代表作」文字；
 * 2. 基金资料页 ProductFundSection.vue 不再渲染 fund-section__rep 小标，
 *    也不 import REPRESENTATIVE_TIP（避免死代码）。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const mgrRep = read("../mgrSection/ManagerRepresentative.vue");
const fund = read("../ProductFundSection.vue");

describe("代表作展示位置纠偏（2026-12-22）", () => {
  it("经理详情页标题保留「代表作」三个字", () => {
    // 取 reptitle 标题那一行，确认文字在问号之前
    expect(mgrRep).toMatch(/mgr-section__reptitle["']?\s*>\s*代表作/);
  });

  it("基金资料页不再渲染「代表作」小标", () => {
    expect(fund).not.toContain("fund-section__rep");
    expect(fund).not.toContain("is_representative");
    expect(fund).not.toContain("representative_basis");
  });

  it("基金资料页不再 import REPRESENTATIVE_TIP（删小标后无死引用）", () => {
    const importLine = fund
      .split("\n")
      .find(l => l.includes("REPRESENTATIVE_TIP"));
    expect(importLine).toBeUndefined();
  });
});
