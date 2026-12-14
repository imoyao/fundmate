/**
 * 识别截断提示（2026-12-08 瘦身后仍在用的部分）。
 *
 * 后端曾经静默截断——界面只显示前 N 条、也不说还有剩下的，用户以为识别全了。
 * 现在只剩自选页 `OcrCandidateList` 用它（导入向导与 E账户的预览表各有自己的
 * 行数对账），`duplicateNoticeOf` 已上收到 `@/constants/ocr`。
 *
 * 判据只盯两件容易出错的事：
 * 1. 截断时必须同时说清「总数 / 展示数 / 上限」，只报其中一个用户仍不知道差多少；
 * 2. 旧后端不返回 total/returned/limit 时**静默**，不得把 undefined 拼进文案。
 */
import { describe, expect, it } from "vitest";
import { truncationNoticeOf } from "../recognizerImportModel";

describe("识别截断提示", () => {
  it("truncated=true 时明确告知总数/展示数/上限", () => {
    const msg = truncationNoticeOf(30, {
      total: 60,
      returned: 30,
      limit: 200,
      truncated: true
    });
    expect(msg).toContain("共识别到 60 条");
    expect(msg).toContain("仅展示前 30 条");
    expect(msg).toContain("剩余 30 条");
  });

  it("未截断或缺字段时静默（兼容旧后端）", () => {
    expect(
      truncationNoticeOf(35, { total: 35, returned: 35, truncated: false })
    ).toBe("");
    expect(truncationNoticeOf(35, {})).toBe("");
    expect(truncationNoticeOf(35)).toBe("");
  });
});
