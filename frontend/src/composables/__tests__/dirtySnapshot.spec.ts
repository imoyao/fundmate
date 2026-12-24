/**
 * 脏快照归一化单测（#4062）。
 *
 * 这层解决的是「用户什么都没输入，却被问『确定放弃吗』」里最常见的一类：
 * 前后两次快照的值**肉眼等价**，只是空值写法 / 首尾空白 / 对象键序不同。
 *
 * 判据边界也要一并钉住：归一化**不是**放宽脏判定，真的换了值（含清空有值字段）
 * 仍必须判脏——否则会变成「改了点关闭也静默丢弃」的反向事故。
 */
import { describe, it, expect } from "vitest";
import { normalizeDirtyValue, toSnapshotJson } from "../dirtySnapshot";

describe("toSnapshotJson", () => {
  it("null / undefined / 空串视为同一个空值", () => {
    const snapshot = toSnapshotJson({ price: null, fee: undefined, notes: "" });
    expect(toSnapshotJson({ price: "", fee: null, notes: undefined })).toBe(
      snapshot
    );
  });

  it("0 与 false 不与空值合并（它们是用户真的填过的值）", () => {
    expect(toSnapshotJson({ fee: 0 })).not.toBe(toSnapshotJson({ fee: null }));
    expect(toSnapshotJson({ pinned: false })).not.toBe(
      toSnapshotJson({ pinned: null })
    );
  });

  it("字符串首尾空白不算改动", () => {
    expect(toSnapshotJson({ notes: " 定投 " })).toBe(
      toSnapshotJson({ notes: "定投" })
    );
  });

  it("对象键顺序不算改动（Object.assign / 后端字段顺序会变）", () => {
    expect(toSnapshotJson({ a: 1, b: 2 })).toBe(toSnapshotJson({ b: 2, a: 1 }));
  });

  it("数组保持顺序（标签 / 分组 / 明细行的顺序是用户可感知的）", () => {
    expect(toSnapshotJson({ ids: [1, 2] })).not.toBe(
      toSnapshotJson({ ids: [2, 1] })
    );
  });

  it("NaN / Infinity 归到空值（el-input-number 清空后可能写出来）", () => {
    expect(toSnapshotJson({ amount: Number.NaN })).toBe(
      toSnapshotJson({ amount: "" })
    );
  });

  it("嵌套结构同样归一化", () => {
    expect(toSnapshotJson({ fee: { rate: null, min: " 0.5 " } })).toBe(
      toSnapshotJson({ fee: { min: "0.5", rate: "" } })
    );
  });

  it("真的改了值仍然不等（不放松脏判定）", () => {
    expect(toSnapshotJson({ reason: "低估" })).not.toBe(
      toSnapshotJson({ reason: "高估" })
    );
    // 有值 → 清空：这是用户动作，必须判脏
    expect(toSnapshotJson({ reason: "低估" })).not.toBe(
      toSnapshotJson({ reason: "" })
    );
  });
});

describe("normalizeDirtyValue", () => {
  it("Date 取 ISO 串（避免同一时刻两种写法）", () => {
    const date = new Date("2026-12-24T01:02:03.000Z");
    expect(toSnapshotJson({ at: date })).toBe(
      toSnapshotJson({ at: "2026-12-24T01:02:03.000Z" })
    );
    expect(normalizeDirtyValue(date)).toBe("2026-12-24T01:02:03.000Z");
  });
});
