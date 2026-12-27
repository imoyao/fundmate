import { describe, expect, it, vi } from "vitest";

/**
 * 增加线索表单的 multipart 契约（2026-12-27 实测修复）：
 * 旧实现无论有没有真实文件，都伪造一个 `new File([...])` 塞进 form，
 * 让后端 `has_file` 恒真，永远走不到 `_from_url` 抓公网正文 / `_from_text` 分流。
 * 该回归测试锁死「只有真实文件才 append file」。
 */
const { request } = vi.hoisted(() => ({
  request: vi.fn().mockResolvedValue({ data: {} })
}));
vi.mock("@/utils/http", () => ({ http: { request } }));

import { createResearchMaterial } from "../research";

const base = {
  subjectKey: "110011",
  title: "线索",
  visibility: "private" as const,
  storageBackend: "default" as const,
  sourceType: "纯文本"
};

describe("createResearchMaterial · URL / 正文不得伪造文件", () => {
  it("粘贴正文时只带 content，不伪造 file", async () => {
    await createResearchMaterial({ ...base, content: "一段正文" });
    const [, , config] = request.mock.calls[0];
    const form = config.data as FormData;
    expect(form.get("content")).toBe("一段正文");
    expect(form.has("file")).toBe(false);
  });

  it("填网页链接时只带 url/site，不伪造 file", async () => {
    await createResearchMaterial({
      ...base,
      sourceType: "URL 链接",
      url: "https://example.com/a",
      site: "example.com"
    });
    const [, , config] = request.mock.calls[0];
    const form = config.data as FormData;
    expect(form.get("url")).toBe("https://example.com/a");
    expect(form.has("file")).toBe(false);
  });

  it("选了真实文件时才 append file", async () => {
    const file = new File(["%PDF-1.7"], "a.pdf", {
      type: "application/pdf"
    });
    await createResearchMaterial({ ...base, sourceType: "PDF", file });
    const [, , config] = request.mock.calls[0];
    const form = config.data as FormData;
    expect(form.get("file")).toBeTruthy();
  });
});
