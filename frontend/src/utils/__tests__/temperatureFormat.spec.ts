/**
 * 温度展示辅助纯函数测试（#3570）。
 *
 * 档位贴标守卫——语义未实证 / 无 label 的来源不得套通用温度阈值贴档，
 * 否则空 label 被 TemperatureLevelBadge 的 `|| "适中"` 兜底成伪解读。
 * 来源展示已收敛到页脚统一标注（不在表格逐行展示），故移除原 displaySource 映射用例。
 */
import { describe, it, expect } from "vitest";
import { hasVerifiedLevel } from "../temperatureFormat";

describe("hasVerifiedLevel 档位贴标守卫", () => {
  it("语义未实证来源即便有 label 也不贴档", () => {
    expect(hasVerifiedLevel("jiucaishuo_industry", "适中")).toBe(false);
  });

  it("无 label（空串/null/undefined）一律不贴档", () => {
    expect(hasVerifiedLevel("qieman", "")).toBe(false);
    expect(hasVerifiedLevel("qieman", null)).toBe(false);
    expect(hasVerifiedLevel("qieman", undefined)).toBe(false);
  });

  it("正常来源 + 有效 label 才贴档", () => {
    expect(hasVerifiedLevel("qieman", "偏高")).toBe(true);
    expect(hasVerifiedLevel("self_calc", "偏低")).toBe(true);
  });
});
