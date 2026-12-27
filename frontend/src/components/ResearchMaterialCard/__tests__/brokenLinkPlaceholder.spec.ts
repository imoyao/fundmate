/**
 * #4084 断链预期态 · 前端占位卡断言（设计稿 §9.11.3）。
 *
 * 验收判据 4：原件不可见时，标题 / AI 摘要 / 备注 / 判断全部保留，
 * 只有原件位显示派生文案；组件与文案不含「记录已删除」语义。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { buildMaterialCardView, BROKEN_ORIGINAL_HINT } from "../model";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const component = read("../index.vue");
const DELETION_WORDS = [
  "记录已删除",
  "已删除",
  "素材丢失",
  "原件已删除",
  "数据已清除"
];

const MATERIAL = {
  title: "2023 年访谈",
  aiSummary: "AI 摘要：自述长期持有，未注明统计截止日",
  note: "我当时的判断依据：波动是价格而非风险",
  originalHint: BROKEN_ORIGINAL_HINT
};
const JUDGMENTS = [
  { title: "消费护城河仍在", occurredAt: "2023-06-20", direction: "bull" },
  {
    title: "改为观察规模与风格约束",
    occurredAt: "2025-09-18",
    direction: "watch"
  }
];

describe("ResearchMaterialCard 断链预期态（#4084）", () => {
  it("撤销授权前后仅原件位切换，标题/摘要/备注/判断原样保留", () => {
    const before = buildMaterialCardView(
      { ...MATERIAL, originalStatus: "available", downloadUrl: "byo://essay" },
      JUDGMENTS
    );
    const after = buildMaterialCardView(
      { ...MATERIAL, originalStatus: "unavailable", downloadUrl: null },
      JUDGMENTS
    );

    expect(before.title).toBe(after.title);
    expect(before.aiSummary).toBe(after.aiSummary);
    expect(before.note).toBe(after.note);
    expect(before.judgments).toEqual(after.judgments);
    expect(before.showOriginalPlaceholder).toBe(false);
    expect(before.downloadUrl).toBe("byo://essay");
    expect(after.showOriginalPlaceholder).toBe(true);
    expect(after.originalPlaceholderText).toBe("原件不可见，重新授权后可恢复");
    expect(after.downloadUrl).toBeNull();
  });

  it("占位文案来自后端派生提示，不自行编造删除语义", () => {
    const view = buildMaterialCardView(
      { ...MATERIAL, originalStatus: "unavailable" },
      JUDGMENTS
    );
    expect(view.originalPlaceholderText).toBe(BROKEN_ORIGINAL_HINT);
    expect(view.originalPlaceholderText).not.toMatch(/删除|丢失|清除/);
    expect(JSON.stringify(view)).not.toMatch(
      new RegExp(DELETION_WORDS.join("|"))
    );
  });

  it("组件模板保留四类内容且原件位独立，无「记录已删除」语义", () => {
    expect(component).toContain("{{ view.title }}");
    expect(component).toContain("{{ view.aiSummary }}");
    expect(component).toContain("{{ view.note }}");
    expect(component).toContain('v-for="(item, index) in view.judgments"');
    expect(component).toContain('v-if="view.showOriginalPlaceholder"');
    expect(component).toContain("{{ view.originalPlaceholderText }}");
    expect(component).toContain("AI 生成 · 待核对");
    for (const word of DELETION_WORDS) {
      expect(component).not.toContain(word);
    }
  });

  it("样式全走语义令牌，无硬编码 hex", () => {
    const styleBlock = component.slice(component.indexOf("<style"));
    expect(styleBlock).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    expect(styleBlock).toContain("var(--brand-bg)");
    expect(styleBlock).toContain("var(--brand-ink)");
  });
});
