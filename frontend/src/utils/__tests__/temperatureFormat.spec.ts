/**
 * 温度展示辅助纯函数测试（#3570）。
 *
 * 钉两件事：
 * 1. 来源中文映射——已知键必须出中文（Ph/TF 的 `jiucaishuo_industry` 曾漏配，
 *    `?? source` 兜底把裸键抬上屏）；未知键仍回退原文保持兼容。
 * 2. 档位贴标守卫——语义未实证 / 无 label 的来源不得套通用温度阈值贴档，
 *    否则空 label 被 TemperatureLevelBadge 的 `|| "适中"` 兜底成伪解读。
 */
import { describe, it, expect } from "vitest";
import { TEMP_SOURCE_LABELS } from "@/constants";
import { displaySource, hasVerifiedLevel } from "../temperatureFormat";

describe("displaySource / tempSourceLabel 映射", () => {
  it("全部已知来源键都有中文显示名（不含 default 兜底键）", () => {
    for (const [key, label] of Object.entries(TEMP_SOURCE_LABELS)) {
      if (key === "default") continue;
      expect(label, `来源 ${key} 缺中文映射`).toBeTruthy();
      expect(label).not.toBe(key);
    }
  });

  it("PH/TF 的 jiucaishuo_industry 映射到「韭圈儿」", () => {
    expect(displaySource("jiucaishuo_industry")).toBe("韭圈儿");
  });

  it("未知键仍回退原文（保持兼容，不吞数据）", () => {
    expect(displaySource("some_future_source")).toBe("some_future_source");
  });
});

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
