import { describe, expect, it } from "vitest";
import type { StatusKind } from "../statusKind";
import { statusVariantOf } from "../statusVariant";

/**
 * kind→variant 映射的守约：
 * 1. Record<StatusKind,…> 已由 TS 保证 11 态全覆盖（漏写即编译错）；
 * 2. 运行期再钉一遍映射值本身——严重度语义（error=danger、ok=success）写反
 *    时这里转红。
 */
describe("statusVariantOf", () => {
  it("错误行是 danger、正常行是 success（严重度底线）", () => {
    expect(statusVariantOf("error")).toBe("danger");
    expect(statusVariantOf("ok")).toBe("success");
  });

  it("需要动手或核对的态全部 warning", () => {
    const warnings: StatusKind[] = [
      "linkWarning",
      "duplicate",
      "duplicateWarning",
      "missingCode",
      "mismatch",
      "calculated"
    ];
    for (const k of warnings) expect(statusVariantOf(k)).toBe("warning");
  });

  it("需要看一眼但不是问题的态全部 info", () => {
    const infos: StatusKind[] = ["consumed", "blocked", "feeExplained"];
    for (const k of infos) expect(statusVariantOf(k)).toBe("info");
  });

  it("值域不超出四语义色（与 ImportStatusTag variant 对齐）", () => {
    const all: StatusKind[] = [
      "consumed",
      "linkWarning",
      "duplicate",
      "duplicateWarning",
      "error",
      "missingCode",
      "blocked",
      "mismatch",
      "feeExplained",
      "calculated",
      "ok"
    ];
    for (const k of all)
      expect(["success", "warning", "info", "danger"]).toContain(
        statusVariantOf(k)
      );
  });
});
