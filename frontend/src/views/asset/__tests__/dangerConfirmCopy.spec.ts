/**
 * 危险删除确认文案守卫（#3861）。
 *
 * 回归形态：不可逆删除的最后一步用泛化动词（「确定」/「确认删除」/「确认清理」）、
 * 或组合删除退回轻量 popconfirm。判据：
 *   1. 自选移除按钮随范围动态（含「彻底删除」语义）；
 *   2. 删除账户按钮带对象/条数；
 *   3. 清理孤儿按钮具体（不再「确认清理」）；
 *   4. 组合删除走 PortfolioDeleteDialog 对话框，两处 popconfirm 已移除。
 *
 * 判据纪律：断言完整子串，不是裸标识符。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const watchlist = read("../watchlist/components/WatchlistRemoveDialog.vue");
const deleteLedger = read("../ledgers/components/DeleteLedgerDialog.vue");
const orphan = read("../ledgers/components/OrphanCleanupDialogs.vue");
const card = read("../portfolio/components/PortfolioCard.vue");
const detail = read("../portfolio/detail.vue");
const delDialog = read("../portfolio/components/PortfolioDeleteDialog.vue");

describe("危险删除确认文案（#3861）", () => {
  it("自选移除按钮随范围动态，含「彻底删除」语义，无泛化「确定」", () => {
    expect(watchlist).toContain("confirmText");
    expect(watchlist).toContain("移除并彻底删除");
    expect(watchlist).toContain("从当前分组移除");
    // 旧的裸「确定」按钮已消失
    expect(watchlist).not.toMatch(/>\s*确定\s*</);
  });

  it("删除账户按钮带对象 / 持仓条数", () => {
    expect(deleteLedger).toContain("删除账户及 ");
    expect(deleteLedger).toContain("删除账户");
    expect(deleteLedger).not.toContain("确认删除");
  });

  it("清理孤儿按钮具体，不再「确认清理」", () => {
    expect(orphan).toContain("清理全部未归置持仓");
    expect(orphan).not.toContain("确认清理");
  });

  it("组合删除走对话框，两处 popconfirm 已移除", () => {
    expect(card).toContain("PortfolioDeleteDialog");
    expect(detail).toContain("PortfolioDeleteDialog");
    expect(card).not.toContain("el-popconfirm");
    expect(detail).not.toContain("el-popconfirm");
  });

  it("组合删除对话框写清后果与具体动作", () => {
    expect(delDialog).toContain("删除组合");
    expect(delDialog).toContain("关联账户将自动解绑");
    expect(delDialog).toContain("此操作不可恢复");
  });
});
