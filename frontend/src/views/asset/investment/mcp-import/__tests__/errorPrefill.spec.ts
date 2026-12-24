/**
 * 错误行补录预填纯口径单测（设计 docs/design/error-row-prefill.md §4/§6）。
 *
 * 这些断言钉的是「绝不能把错误数据当真账填进表单」：
 * - flow_row 的 0 默认值不能混进 raw 解析；
 * - 快照必须一次性消费（刷新/再来不二次回填）；
 * - 上游代码/日期不可解析时空串不预填。
 */
import { describe, expect, it } from "vitest";

import {
  buildErrorPrefill,
  ERROR_PREFILL_KEY,
  filledFieldCount,
  parseRawNumbers,
  takeErrorPrefill
} from "../components/errorPrefill";

function memoryStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
    removeItem: (k: string) => void map.delete(k),
    map
  };
}

describe("parseRawNumbers：raw 数值严格解析", () => {
  it("正数按字段带出，多个 key 取第一个可解析的", () => {
    expect(
      parseRawNumbers({
        entryCount: "100",
        entryPrice: "1.5",
        entryMoney: "150",
        feeTotal: "2.5"
      })
    ).toEqual({ quantity: 100, price: 1.5, amount: 150, fee: 2.5 });
    expect(parseRawNumbers({ entryCount: "", transCount: "20" }).quantity).toBe(
      20
    );
  });

  it("0 / 负数 / NaN / Infinity / 非数字 / 空串一律不带（绝不写 0 进表单）", () => {
    expect(
      parseRawNumbers({
        entryCount: "0",
        transCount: "-5",
        entryPrice: "abc",
        entryMoney: "Infinity",
        feeTotal: ""
      })
    ).toEqual({});
  });
});

describe("buildErrorPrefill：真相源是 raw 而非结构化字段", () => {
  it("代码/名称/日期从 raw 取；raw 没给就不编", () => {
    const data = buildErrorPrefill({
      raw: {
        opName: "基金申购",
        stockCode: "000001",
        stockName: "测试基金",
        entryDate: "2026-12-16"
      },
      symbol: "should-be-ignored",
      ledgerId: 42,
      error: "上游操作名未登记映射"
    });
    expect(data.symbol).toBe("000001");
    expect(data.name).toBe("测试基金");
    expect(data.tradeDate).toBe("2026-12-16");
    expect(data.opName).toBe("基金申购");
    expect(data.ledgerId).toBe(42);
  });

  it("上游代码不可解析（空 raw）→ 空串，不拿结构化字段兜底", () => {
    const data = buildErrorPrefill({
      raw: {},
      symbol: "",
      error: "没有证券代码"
    });
    expect(data.symbol).toBe("");
    expect(data.tradeDate).toBe("");
  });
});

describe("对账中心补记预填（#3961）", () => {
  it("保留来源与资产类型；默认来源仍为连接器", () => {
    const reconcile = buildErrorPrefill({
      source: "reconcile",
      opName: "买入",
      ledgerId: 20,
      symbol: "025476",
      name: "银华瑞和混合C",
      assetType: "fund",
      error: ""
    });
    expect(reconcile).toMatchObject({
      source: "reconcile",
      assetType: "fund",
      ledgerId: 20,
      symbol: "025476",
      name: "银华瑞和混合C",
      tradeDate: ""
    });

    const connector = buildErrorPrefill({ raw: { opName: "买入" } });
    expect(connector.source).toBe("connector");
    expect(connector).not.toHaveProperty("assetType");
  });
});

describe("takeErrorPrefill：一次性消费", () => {
  it("写入后读一次拿到、立刻删除；再读返回 null", () => {
    const storage = memoryStorage();
    const data = buildErrorPrefill({ raw: { opName: "买入" }, error: "x" });
    storage.setItem(ERROR_PREFILL_KEY, JSON.stringify(data));

    expect(takeErrorPrefill(storage)).toEqual(data);
    expect(storage.getItem(ERROR_PREFILL_KEY)).toBeNull();
    expect(takeErrorPrefill(storage)).toBeNull();
  });

  it("损坏 JSON / 版本不符 → null 降级，不抛异常", () => {
    const storage = memoryStorage();
    storage.setItem(ERROR_PREFILL_KEY, "{bad json");
    expect(takeErrorPrefill(storage)).toBeNull();

    storage.setItem(ERROR_PREFILL_KEY, JSON.stringify({ version: 99 }));
    expect(takeErrorPrefill(storage)).toBeNull();
  });

  it("filledFieldCount 只数真实回填项（error/opName 不算）", () => {
    const data = buildErrorPrefill({
      raw: { opName: "买入", stockCode: "600000", entryMoney: "1000" },
      ledgerId: 3,
      name: "测试",
      error: "未映射"
    });
    expect(filledFieldCount(data)).toBe(4); // ledgerId + symbol + name + amount
  });
});
