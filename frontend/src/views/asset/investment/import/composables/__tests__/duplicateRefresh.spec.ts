import { describe, expect, it } from "vitest";
import {
  convergeBeforeSubmit,
  mergeRefreshedDuplicates
} from "../duplicateRefresh";
import type { PreviewRow } from "../previewRow";

/** 构造一行（带前端客户端字段），验证合并不会把它们冲掉 */
function row(over: Record<string, unknown> = {}): PreviewRow {
  return {
    _rowKey: "row_0",
    symbol: "010710",
    name: "测试基金",
    op_type: "buy",
    trade_date: "2025-09-24",
    quantity: 657.12,
    price: 1.5218,
    amount: 1000.01,
    is_duplicate: false,
    hash_stale: true,
    _ignored: false,
    ...over
  } as PreviewRow;
}

describe("mergeRefreshedDuplicates（2026-12-14 导入 0 条事故）", () => {
  it("把后端判重字段合并回同键行，并保留客户端字段", () => {
    const current = [row()];
    const refreshed = [
      {
        ...current[0],
        is_duplicate: true,
        duplicate_reason: "near",
        duplicate_of: { id: 42, confirm_date: "2025-09-24", amount: 1000.01 },
        import_hash: "recomputed",
        hash_stale: false
      }
    ];

    const changed = mergeRefreshedDuplicates(current, refreshed);

    expect(changed).toHaveLength(1);
    expect(current[0].is_duplicate).toBe(true);
    expect(current[0].duplicate_reason).toBe("near");
    expect(current[0].import_hash).toBe("recomputed");
    expect(current[0].hash_stale).toBe(false);
    // 前端客户端字段一个都不能丢
    expect(current[0]._rowKey).toBe("row_0");
    expect(current[0]._ignored).toBe(false);
  });

  it("未变化的判重结果不算 changed（避免无谓重渲染）", () => {
    const current = [row({ is_duplicate: false, hash_stale: false })];
    const changed = mergeRefreshedDuplicates(current, [{ ...current[0] }]);
    expect(changed).toHaveLength(0);
  });

  it("找不到匹配 _rowKey 的后端行直接忽略（不新增、不误改）", () => {
    const current = [row()];
    const changed = mergeRefreshedDuplicates(current, [
      { ...current[0], _rowKey: "row_999", is_duplicate: true } as PreviewRow
    ]);
    expect(changed).toHaveLength(0);
    expect(current[0].is_duplicate).toBe(false);
  });
});

describe("convergeBeforeSubmit（重复行提交前拦截）", () => {
  const isBlocked = (_r: PreviewRow) => false;

  it("新判为重复的行被剔除并返回，供界面提示", () => {
    const clean = row({ _rowKey: "row_0" });
    const dup = row({ _rowKey: "row_1", is_duplicate: true });
    const result = convergeBeforeSubmit([clean, dup], isBlocked);

    expect(result.rows).toEqual([clean]);
    expect(result.blocked).toEqual([dup]);
  });

  it("错误行 / 已忽略行 / 不可入账行一并剔除", () => {
    const err = row({ _rowKey: "row_0", error: "解析失败" });
    const ignored = row({ _rowKey: "row_1", _ignored: true });
    const clean = row({ _rowKey: "row_2" });
    const result = convergeBeforeSubmit([err, ignored, clean], isBlocked);

    expect(result.rows).toEqual([clean]);
    expect(result.blocked).toHaveLength(0);
  });

  it("keep_duplicate 逃生门已关闭：带该标的重复行照样拦截", () => {
    const kept = row({
      _rowKey: "row_0",
      is_duplicate: true,
      keep_duplicate: true
    });
    const result = convergeBeforeSubmit([kept], isBlocked);

    expect(result.rows).toHaveLength(0);
    expect(result.blocked).toEqual([kept]);
  });
});
