/**
 * 成功提示证据 + 核验入口守卫（#3871）。
 *
 * 回归形态：成功提示只说泛化结论（「记账成功」「交易已删除」），不说清对象，
 * 也不给「去哪看」。判据：
 *   1. 记账成功带标的；
 *   2. 交易删除带对象（哪一笔）+ 保留「持仓已重算」影响；
 *   3. 加自选提示给「查看自选」核验入口。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const submit = read("../../../composables/usePositionSubmit.ts");
const txnActions = read(
  "../../../components/TransactionTable/TransactionActionProvider.vue"
);
const explore = read("../../explore/composables/useExploreWatchlist.ts");

describe("成功提示证据 + 核验入口（#3871）", () => {
  it("记账成功带标的，不再只说「记账成功」", () => {
    expect(submit).toContain("已记账「");
    expect(submit).toContain("持仓已更新");
    expect(submit).not.toContain('ElMessage.success("记账成功")');
  });

  it("交易删除带对象 + 保留「持仓已重算」影响", () => {
    expect(txnActions).toContain("已删除「");
    expect(txnActions).toContain("持仓已重算");
    expect(txnActions).not.toContain(
      'ElMessage.success("交易已删除，持仓已重算")'
    );
  });

  it("加自选提示给「查看自选」核验入口", () => {
    expect(explore).toContain("查看自选");
    expect(explore).toContain('router.push("/watchlist")');
  });
});
