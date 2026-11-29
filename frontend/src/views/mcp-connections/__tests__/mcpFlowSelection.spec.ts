import { describe, expect, it } from "vitest";

import type { McpFlowRow } from "@/api/mcp";
import {
  defaultCheckedKeys,
  isImportable,
  keyFlowRows,
  pickedRows,
  togglePageKeys,
  toggleRowKey
} from "../mcpFlowSelection";

/** 造一行预览数据：只写被断言用到的字段，其余走默认值 */
function flowRow(overrides: Partial<McpFlowRow> = {}): McpFlowRow {
  return {
    trade_date: "2026-11-20",
    type: "stock",
    symbol: "SZ159316",
    name: "恒生科技ETF",
    op_type: "buy",
    quantity: 3500,
    price: 9.6,
    amount: 3360,
    fee: 0.4,
    account_name: "股票账户",
    ledger_id: 11,
    import_hash: "abc",
    source: "ths_stock",
    is_duplicate: false,
    error: null,
    ...overrides
  };
}

describe("keyFlowRows", () => {
  it("同指纹多行（分笔成交）拿到不同 key", () => {
    const rows = keyFlowRows([flowRow(), flowRow()]);
    expect(rows[0]._key).not.toBe(rows[1]._key);
  });

  it("错误行 import_hash 是空串，靠索引前缀仍然唯一", () => {
    const rows = keyFlowRows([
      flowRow({ import_hash: "", error: "未登记的操作名" }),
      flowRow({ import_hash: "", error: "日期不可解析" })
    ]);
    expect(new Set(rows.map(row => row._key)).size).toBe(2);
  });

  it("不改动原行字段（key 之外与输入一致）", () => {
    const source = flowRow({ import_hash: "xyz" });
    const [keyed] = keyFlowRows([source]);
    const { _key, ...rest } = keyed;
    expect(rest).toEqual(source);
    expect(_key).toBe("0:xyz");
  });
});

describe("defaultCheckedKeys", () => {
  it("只勾新增：重复行默认不勾", () => {
    const checked = defaultCheckedKeys([
      flowRow({ import_hash: "new" }),
      flowRow({ import_hash: "dup", is_duplicate: true })
    ]);
    expect(checked.has("0:new")).toBe(true);
    expect(checked.has("1:dup")).toBe(false);
  });

  it("错误行即便不是重复也不勾", () => {
    const checked = defaultCheckedKeys([
      flowRow({ import_hash: "", error: "未登记的操作名" })
    ]);
    expect(checked.size).toBe(0);
  });

  it("全是新增时全勾", () => {
    const checked = defaultCheckedKeys([flowRow(), flowRow(), flowRow()]);
    expect(checked.size).toBe(3);
  });
});

describe("isImportable", () => {
  it("error 非空即不可导入", () => {
    expect(isImportable(flowRow())).toBe(true);
    expect(isImportable(flowRow({ error: "x" }))).toBe(false);
  });
});

describe("toggleRowKey", () => {
  it("勾上再点一次取消", () => {
    const rows = keyFlowRows([flowRow()]);
    const on = toggleRowKey(new Set<string>(), rows[0]);
    expect(on.has(rows[0]._key)).toBe(true);
    const off = toggleRowKey(on, rows[0]);
    expect(off.has(rows[0]._key)).toBe(false);
  });

  it("返回新 Set，不改原集合（Vue ref 靠引用变化触发更新）", () => {
    const base = new Set(["0:a"]);
    const rows = keyFlowRows([flowRow()]);
    const next = toggleRowKey(base, rows[0]);
    expect(next).not.toBe(base);
    expect(base.has(rows[0]._key)).toBe(false);
  });
});

describe("togglePageKeys", () => {
  const rows = keyFlowRows([
    flowRow({ import_hash: "p1" }),
    flowRow({ import_hash: "p2", error: "坏行" })
  ]);

  it("全选只收可勾的行，错误行永不进集合", () => {
    const checked = togglePageKeys(new Set<string>(), rows, true);
    expect(checked.has(rows[0]._key)).toBe(true);
    expect(checked.has(rows[1]._key)).toBe(false);
  });

  it("全不选不碰跨页已选的行", () => {
    const other = "99:other";
    const checked = togglePageKeys(new Set([other, rows[0]._key]), rows, false);
    expect(checked.has(rows[0]._key)).toBe(false);
    expect(checked.has(other)).toBe(true);
  });

  it("全选同样不碰跨页已选的行", () => {
    const other = "99:other";
    const checked = togglePageKeys(new Set([other]), rows, true);
    expect(checked.has(other)).toBe(true);
    expect(checked.has(rows[0]._key)).toBe(true);
  });
});

describe("pickedRows", () => {
  it("按 key 取行，并剥掉纯前端的 _key", () => {
    const rows = keyFlowRows([
      flowRow({ import_hash: "a" }),
      flowRow({ import_hash: "b" })
    ]);
    const picked = pickedRows(rows, new Set([rows[0]._key]));
    expect(picked).toHaveLength(1);
    expect("_key" in picked[0]).toBe(false);
    expect(picked[0].import_hash).toBe("a");
  });

  it("没勾任何行时返回空数组（提交按钮禁用靠它）", () => {
    const rows = keyFlowRows([flowRow()]);
    expect(pickedRows(rows, new Set<string>())).toEqual([]);
  });
});
