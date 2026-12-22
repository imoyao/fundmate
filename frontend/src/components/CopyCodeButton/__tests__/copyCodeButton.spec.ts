import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = resolve(__dirname, "../../..");

describe("CopyCodeButton · 复制编码按钮契约（#1864）", () => {
  const src = readFileSync(
    resolve(SRC, "components/CopyCodeButton/index.vue"),
    "utf8"
  );

  it("复用统一剪贴板出口，不另起 navigator.clipboard 实现", () => {
    expect(src).toContain('from "@/directives/copy"');
    expect(src).toContain("copyTextToClipboard");
    expect(src).not.toContain("navigator.clipboard");
  });

  it("空编码不渲染按钮（无死按钮）", () => {
    expect(src).toContain('v-if="value"');
  });

  it("图标为 SVG（lucide），无 emoji", () => {
    expect(src).toContain("lucide:copy");
    expect(src).toContain("lucide:check");
    expect(src).not.toMatch(/[\u{1F300}-\u{1FAFF}]/u);
  });

  it("有 aria-label、成功反馈与 150ms 过渡", () => {
    expect(src).toContain(":aria-label");
    expect(src).toContain("已复制编码");
    expect(src).toContain("transition:");
    expect(src).toContain("150ms ease");
  });

  it("命中区用伪元素扩展而非 padding（design.md 机械约束）", () => {
    expect(src).toContain("copy-code-btn::after");
    expect(src).toContain("inset: -11px");
  });
});
