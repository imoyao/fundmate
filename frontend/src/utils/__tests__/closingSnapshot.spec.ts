/**
 * 盘后收盘快照闸门（`closingSnapshotGate`，源 CNB #1864）。
 *
 * 判据来自一个真实缺陷：`closingSnapshotFetchedFor = today` 写在
 * `if (holdings.length === 0) return` **之前**，而 `start()` 在页面 setup 时
 * holdings 还是空集合 ⇒ 首轮就把当天名额吃掉 ⇒ 后来了数据也没有第二次机会
 * ⇒ 收盘后「当日盈亏」整列空白（股票和基金都没有）。
 *
 * 故本组用例把「**holdings 空不得消耗名额**」钉死，并顺带锁住另外三道闸。
 */
import { describe, expect, it } from "vitest";
import { closingSnapshotGate } from "../closingSnapshot";

const TODAY = "2026-12-21";
const base = {
  now: new Date(2026, 11, 21, 23, 0),
  today: TODAY,
  fetchedFor: null as string | null,
  isTradingDay: true,
  afterClose: true,
  holdingsCount: 12
};

describe("closingSnapshotGate：盘后收盘快照取数闸门", () => {
  it("交易日盘后 + 数据就绪 + 未取过 → 取", () => {
    expect(closingSnapshotGate(base)).toEqual({ proceed: true, reason: "ok" });
  });

  it("holdings 为空 → 不取，且 reason 明确（#1864 根因：此时不得消耗当天名额）", () => {
    const r = closingSnapshotGate({ ...base, holdingsCount: 0 });
    expect(r).toEqual({ proceed: false, reason: "holdings-empty" });
  });

  it("holdings 就绪后（名额仍未被消耗）→ 取得到", () => {
    const first = closingSnapshotGate({ ...base, holdingsCount: 0 });
    expect(first.proceed).toBe(false);
    // 首轮不置标记 ⇒ fetchedFor 仍是 null ⇒ 数据到位这一轮能取到
    const second = closingSnapshotGate({
      ...base,
      fetchedFor: null,
      holdingsCount: 12
    });
    expect(second).toEqual({ proceed: true, reason: "ok" });
  });

  it("当天已取过 → 不再取", () => {
    expect(closingSnapshotGate({ ...base, fetchedFor: TODAY })).toEqual({
      proceed: false,
      reason: "already-fetched-today"
    });
  });

  it("非交易日（周末 / 法定假日 / 日历接口失败）→ 不取", () => {
    expect(closingSnapshotGate({ ...base, isTradingDay: false })).toEqual({
      proceed: false,
      reason: "not-trading-day"
    });
  });

  it("盘中 / 开盘前 → 不取（盘前数据与上一交易日同源）", () => {
    expect(closingSnapshotGate({ ...base, afterClose: false })).toEqual({
      proceed: false,
      reason: "not-after-close"
    });
  });

  it("跨天：昨天取过不等于今天取过", () => {
    expect(closingSnapshotGate({ ...base, fetchedFor: "2026-12-20" })).toEqual({
      proceed: true,
      reason: "ok"
    });
  });
});
