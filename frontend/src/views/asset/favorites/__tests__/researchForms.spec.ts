import { describe, expect, it } from "vitest";
import {
  BODY_MAX,
  TITLE_MAX,
  currentSnapshotOf,
  detectSourceType,
  isPublicHttpUrl,
  validateMaterial,
  validateSnapshot
} from "../researchForms";
import type { ResearchSnapshotItem } from "@/api/research";

const fileOf = (name: string, type = "") => ({ name, type }) as File;

describe("researchForms · 增加线索与记一次复盘", () => {
  it("自动识别按文件扩展名与链接推断，手动指定优先", () => {
    expect(detectSourceType(null, "", null)).toBe("auto");
    expect(detectSourceType(null, "https://example.com/a", null)).toBe(
      "URL 链接"
    );
    expect(detectSourceType(fileOf("a.pdf"), "", null)).toBe("PDF");
    expect(detectSourceType(fileOf("a.docx"), "", null)).toBe("Word");
    expect(detectSourceType(fileOf("a.md"), "", null)).toBe("Markdown");
    expect(detectSourceType(fileOf("a.txt"), "", null)).toBe("纯文本");
    expect(detectSourceType(fileOf("a.png", "image/png"), "", null)).toBe(
      "截图"
    );
    expect(detectSourceType(fileOf("a.pdf"), "", "Markdown")).toBe("Markdown");
  });

  it("链接仅允许公网 http/https，拒绝内网与环回", () => {
    expect(isPublicHttpUrl("https://example.com/a")).toBe(true);
    expect(isPublicHttpUrl("http://example.com/a")).toBe(true);
    expect(isPublicHttpUrl("localhost:8000")).toBe(false);
    expect(isPublicHttpUrl("http://127.0.0.1/a")).toBe(false);
    expect(isPublicHttpUrl("http://192.168.1.1/a")).toBe(false);
    expect(isPublicHttpUrl("ftp://example.com/a")).toBe(false);
  });

  it("私有存储只允许私有可见，且必须已连接", () => {
    const base = {
      subjectKey: "110011",
      file: null,
      url: "",
      text: "正文",
      title: "标题",
      visibility: "private" as const,
      storageBackend: "default" as const,
      byoConnected: false,
      sourceType: "纯文本"
    };
    expect(validateMaterial(base)).toBe("");
    expect(validateMaterial({ ...base, storageBackend: "byo" })).toContain(
      "还没连接"
    );
    expect(
      validateMaterial({
        ...base,
        storageBackend: "byo",
        byoConnected: true,
        visibility: "public"
      })
    ).toContain("只能自己看");
    expect(
      validateMaterial({
        ...base,
        storageBackend: "byo",
        byoConnected: true
      })
    ).toBe("");
    expect(validateMaterial({ ...base, text: "" })).toContain("请选一个文件");
  });

  it("复盘必填结论与依据，长度硬上限，且不覆盖历史", () => {
    expect(
      validateSnapshot({ subjectKey: "", title: "a", body: "b" })
    ).toContain("请先选一个标的");
    expect(
      validateSnapshot({ subjectKey: "110011", title: "", body: "b" })
    ).toContain("都要填");
    expect(
      validateSnapshot({
        subjectKey: "110011",
        title: "字".repeat(TITLE_MAX + 1),
        body: "依据"
      })
    ).toContain("最多 60 字");
    expect(
      validateSnapshot({
        subjectKey: "110011",
        title: "结论",
        body: "字".repeat(BODY_MAX + 1)
      })
    ).toContain("最多 2000 字");
  });

  it("现行一句话结论优先用户置顶，否则取最新一次", () => {
    const snap = (id: number, occurred: string, isCurrent: boolean) =>
      ({
        id,
        occurred_at: occurred,
        created_at: null,
        is_current: isCurrent,
        title: `结论${id}`
      }) as ResearchSnapshotItem;
    expect(
      currentSnapshotOf([
        snap(1, "2025-01-01", false),
        snap(2, "2026-01-01", true)
      ])?.id
    ).toBe(2);
    expect(
      currentSnapshotOf([
        snap(1, "2025-01-01", true),
        snap(2, "2026-01-01", false)
      ])?.id
    ).toBe(1);
    expect(
      currentSnapshotOf([
        snap(1, "2025-01-01", false),
        snap(2, "2026-01-01", false)
      ])?.id
    ).toBe(2);
    expect(currentSnapshotOf([])).toBeNull();
  });
});
