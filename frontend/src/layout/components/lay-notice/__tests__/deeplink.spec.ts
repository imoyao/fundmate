import { describe, expect, it } from "vitest";
import { deeplinkTarget } from "../deeplink";
import type { NotificationCategory } from "@/api/notification";

/**
 * 站内消息点击目标（#3557 / #3558）。
 *
 * 这些断言的价值在于：拼错 query 名或漏掉一个类别，界面上只表现为「点了没反应」，
 * 控制台没有错误、接口没有异常。四类目标必须逐个钉死，而不是靠 e2e 顺带覆盖。
 */

function link(category: NotificationCategory, sourceKey: string | null) {
  return deeplinkTarget({ category, sourceKey });
}

describe("报告 / 调仓：既有跳转不变（回归）", () => {
  it("报告 → 投资复盘页", () => {
    expect(link("report", null)).toBe("/analysis");
    expect(link("report", "anything")).toBe("/analysis");
  });

  it("调仓单组合 → 组合详情（code 经过编码）", () => {
    expect(link("rebalance", "P0001")).toBe("/portfolio/P0001");
    expect(link("rebalance", "  P0001  ")).toBe("/portfolio/P0001");
    expect(link("rebalance", "P/01")).toBe("/portfolio/P%2F01");
  });

  it("调仓多组合 → 自选页（无法二选一）", () => {
    expect(link("rebalance", "P0001,P0002")).toBe("/watchlist");
  });

  it("调仓没有可用 code → null，不猜一个页面", () => {
    expect(link("rebalance", null)).toBeNull();
    expect(link("rebalance", "")).toBeNull();
    expect(link("rebalance", " , , ")).toBeNull();
  });
});

describe("策略类：深链到策略配置页的对应行（本卡新增）", () => {
  it("symbol:code → /asset/strategies 带两个 query", () => {
    expect(link("strategy", "011452:trend_following")).toBe(
      "/asset/strategies?symbol=011452&strategy=trend_following"
    );
  });

  it("query 值经过编码（避免特殊字符把参数截断）", () => {
    expect(link("strategy", "a&b:swing")).toBe(
      "/asset/strategies?symbol=a%26b&strategy=swing"
    );
  });

  it("用最后一个冒号切分：code 里出现冒号也不会把代码截成半截", () => {
    expect(link("strategy", "011452:ns:swing")).toBe(
      "/asset/strategies?symbol=011452%3Ans&strategy=swing"
    );
  });

  it("source_key 缺一侧 → null（不带着半截参数跳过去，那会筛出空列表）", () => {
    expect(link("strategy", null)).toBeNull();
    expect(link("strategy", "")).toBeNull();
    expect(link("strategy", "011452")).toBeNull();
    expect(link("strategy", ":trend_following")).toBeNull();
    expect(link("strategy", "011452:")).toBeNull();
  });
});

describe("没有落地页的类别：只标已读（用户 2026-12-11 定调）", () => {
  it("system / watchlist → null", () => {
    expect(link("system", "001")).toBeNull();
    expect(link("watchlist", "001")).toBeNull();
  });
});
