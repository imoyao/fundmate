import { describe, expect, it } from "vitest";
import {
  CAPSULE_MAX_ROWS,
  HOLD_CHARS,
  shouldUseMultiline,
  WRAP_TOLERANCE_PX
} from "../useComposerMultiline";

// 判定阈值：胶囊上限两行 × 行高 20 + 容差 12 = 52；超过才进入多行。
const LH = 20;
const wrapThreshold = LH * CAPSULE_MAX_ROWS + WRAP_TOLERANCE_PX;
const longText = "测".repeat(HOLD_CHARS);
const shortText = "测".repeat(HOLD_CHARS - 1);

describe("shouldUseMultiline：多行形态判定（语音输入闪烁回归）", () => {
  it("含换行恒为多行（用户显式分行）", () => {
    expect(shouldUseMultiline("短\n句", 0, LH, false)).toBe(true);
  });

  it("默认单行：1~2 行内容都留在胶囊里（2026-12-22 默认行数回到 1 的判据）", () => {
    // textarea minRows=1 时，单行 21px、两行 40px，都低于阈值 52；
    // 基线若被误改成 1 行（20+12=32），两行内容就会跳卡片——这里先红。
    expect(shouldUseMultiline("短", LH, LH, false)).toBe(false);
    expect(shouldUseMultiline("短", LH * 2, LH, false)).toBe(false);
  });

  it("未达阈值时不进入多行", () => {
    expect(shouldUseMultiline(shortText, wrapThreshold, LH, false)).toBe(false);
  });

  it("超过默认行数 + 容差才进入多行", () => {
    expect(shouldUseMultiline(shortText, wrapThreshold + 1, LH, false)).toBe(
      true
    );
  });

  it("容差边界（恰好等于阈值）不进入，吞掉亚像素抖动", () => {
    expect(shouldUseMultiline(shortText, wrapThreshold, LH, false)).toBe(false);
  });

  it("已在多行：长文本保持，即便 scrollHeight 回落到阈值内（回退迟滞）", () => {
    expect(shouldUseMultiline(longText, 0, LH, true)).toBe(true);
  });

  it("已在多行：短到 HOLD_CHARS 以下才回退到胶囊", () => {
    expect(shouldUseMultiline(shortText, 0, LH, true)).toBe(false);
  });

  it("关键回归：切换多行后宽度变宽、scrollHeight 变小也不回退（无反馈环）", () => {
    // 这是语音输入闪烁的核心场景：进入多行后 textarea 从 ~873px 变 ~1148px，
    // 同段文字折行减少、scrollHeight 从 >52 掉到 40。若判定只看 scrollHeight
    // 就会切回胶囊→宽度变窄→scrollHeight 又>52→再切多行，形成振荡。
    // 迟滞让「已在多行 + 长文本」稳定保持，切断这个环。
    const afterWiden = 40; // 变宽后两行刚好 40px，低于阈值
    expect(shouldUseMultiline(longText, afterWiden, LH, true)).toBe(true);
  });
});
