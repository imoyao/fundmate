/**
 * 经理详情页「在管产品指标矩阵」区块（2026-12-30 走查）。
 *
 * 用户截图里的三处形态，钉住以免回潮：
 * 1. 下一节标题零间距贴在「任职基金」表尾上（本节此前没有任何上边距）；
 * 2. 后端枚举 `no_stint_record` 原样上了页面——三块各写一行「暂无…」，连出三行灰字；
 * 3. 标题右侧的「A / C 份额…」常驻说明被右边缘裁掉。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const source = read("../ManagerEvidenceMatrix.vue");
const template = source.match(/<template>([\s\S]*)<\/template>/)?.[1] ?? "";
const style = source.match(/<style[\s\S]*<\/style>/)?.[0] ?? "";

describe("在管产品指标矩阵 · 与上一节的间距和标题层级", () => {
  it("整节有上边距，与任职基金 / 前十大重仓同一区块节奏", () => {
    const root = style.match(/\.mgr-evidence\s*\{([\s\S]*?)\n\}/)?.[1] ?? "";
    expect(root).toContain("margin-top: var(--space-loose)");
  });

  it("标题与「任职基金」同一 mgr-section__subtitle 层级", () => {
    expect(template).toMatch(
      /class="mgr-section__subtitle mgr-evidence__title"\s*>\s*在管产品指标矩阵/
    );
    expect(template).toMatch(
      /class="mgr-section__subtitle mgr-evidence__title"\s*>\s*职业生涯任职段/
    );
  });
});

describe("空块不渲染", () => {
  it("三块全空时整节不渲染", () => {
    expect(template).toContain('v-if="evidence && hasContent"');
    expect(source).toMatch(
      /rows\.value\.length > 0 \|\|[\s\S]*holding\.value !== null \|\|[\s\S]*careerSegments\.value\.length > 0/
    );
  });

  it("后端 reason 枚举不再进模板（no_stint_record 曾原文直出）", () => {
    expect(source).not.toContain("careerReason");
    expect(template).not.toContain("career_timeline?.reason");
    expect(template).not.toContain("暂无代表作自持数据");
    expect(template).not.toContain("暂无可展示的在管产品矩阵");
  });

  it("有数据的块照常渲染：矩阵 / 自持区间 / 任职段", () => {
    expect(template).toContain('class="detail-table detail-table--fixed');
    expect(template).toContain("代表作自持");
    expect(template).toContain("职业生涯任职段");
    // 断点与跨公司稳定性文案保留
    expect(template).toContain("断点：");
    expect(template).toContain("跨公司稳定性：");
  });
});

describe("口径进问号，不常驻页面", () => {
  it("A/C 份额口径读后端 basis，不再在标题右侧常驻一行", () => {
    expect(template).not.toContain("A / C 份额");
    expect(source).toContain("product_matrix?.basis");
    expect(template).toContain(':text="matrixBasis"');
  });

  it("自持区间口径与跨公司稳定性免责声明走 BasisTip", () => {
    expect(template).toContain("定期报告按区间披露，不折算精确占比");
    expect(template).toContain(':text="stability.disclaimer"');
  });
});
