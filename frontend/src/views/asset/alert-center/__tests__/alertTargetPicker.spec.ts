/**
 * 「添加预警」多选状态回归（源 CNB #1684 三轮：ui-ux 系统性意见第 3 条）。
 *
 * owner 的参考页核心是「多选列表 → 底部全选 → 批量去添加」，而二轮版做成了单选。
 * 这份用例锁四件最容易出错的行为：
 * 1. 多选 / 取消（按 symbol 去重，不产生两条）；
 * 2. 按剩余额度封顶 —— 选满了要**给反馈**，不能静默吞掉点击；
 * 3. 「全选本页」只作用于当前页的可见集合，且是增量补齐（不动其它页签的选择）；
 * 4. 已全选时再点「全选本页」= 取消本页（而不是什么都不做）。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ElMessage } from "element-plus";
import type { WatchlistAlertQuota } from "@/api/watchlistAlerts";
import { useAlertTargetPicker } from "../composables/useAlertTargetPicker";

// ElMessage 会往 document 上挂节点，测试环境是 node，直接替换成空实现
vi.mock("element-plus", () => ({
  ElMessage: { success: vi.fn(), error: vi.fn(), warning: vi.fn() }
}));

const target = (symbol: string) => ({
  key: `${symbol}|||`,
  itemId: 1,
  symbol,
  name: `标的 ${symbol}`
});

const quota = (
  used: number,
  limit: number | null,
  isPaid = limit === null
): WatchlistAlertQuota => ({
  used,
  limit,
  remaining: limit == null ? null : Math.max(0, limit - used),
  is_paid: isPaid
});

describe("添加预警 · 多选", () => {
  beforeEach(() => {
    vi.mocked(ElMessage.warning).mockClear();
  });

  it("多选：连续勾三只都能选上，再点一次即取消", () => {
    const p = useAlertTargetPicker(() => quota(0, 10));
    p.toggle(target("SH600519"));
    p.toggle(target("SZ000001"));
    p.toggle(target("001414"));
    expect(p.picked.value).toHaveLength(3);

    p.toggle(target("SZ000001"));
    expect(p.picked.value.map(t => t.symbol)).toEqual(["SH600519", "001414"]);
    expect(p.isPicked("SZ000001")).toBe(false);
  });

  it("按剩余额度封顶：满了再选给提示，且不选中", () => {
    const p = useAlertTargetPicker(() => quota(8, 10)); // 还剩 2 条
    p.toggle(target("A"));
    p.toggle(target("B"));
    p.toggle(target("C"));
    expect(p.picked.value).toHaveLength(2);
    expect(p.isPicked("C")).toBe(false);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      expect.stringContaining("最多可选 2 只")
    );
  });

  it("付费（limit=null）：不设上限，也不弹额度提示", () => {
    const p = useAlertTargetPicker(() => quota(99, null));
    for (let i = 0; i < 12; i += 1) p.toggle(target(`S${i}`));
    expect(p.picked.value).toHaveLength(12);
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it("配额缺失（接口未回）：不拦（不把「还没问出来」当成已满）", () => {
    const p = useAlertTargetPicker(() => null);
    p.toggle(target("A"));
    expect(p.picked.value).toHaveLength(1);
  });
});

describe("添加预警 · 全选本页", () => {
  beforeEach(() => {
    vi.mocked(ElMessage.warning).mockClear();
  });

  const pool = ["A", "B", "C"].map(target);
  const pageSymbols = ["A", "B", "C"];

  it("一次补齐本页未选的（不重复追加已选的）", () => {
    const p = useAlertTargetPicker(() => quota(0, 10));
    p.toggle(target("A"));
    p.toggleSelectAll(pool, pageSymbols);
    expect(p.picked.value.map(t => t.symbol)).toEqual(["A", "B", "C"]);
    expect(p.allPickedOf(pageSymbols)).toBe(true);
  });

  it("已全选时再点 = 取消本页已选，不动其它页签留下的选择", () => {
    const p = useAlertTargetPicker(() => quota(0, 10));
    p.toggle(target("OTHER")); // 来自另一个页签
    p.toggleSelectAll(pool, pageSymbols);
    expect(p.allPickedOf(pageSymbols)).toBe(true);

    p.toggleSelectAll(pool, pageSymbols);
    expect(p.picked.value.map(t => t.symbol)).toEqual(["OTHER"]);
  });

  it("剩余额度不够全选：只补到额度上限，并说明原因", () => {
    const p = useAlertTargetPicker(() => quota(8, 10)); // 还剩 2
    p.toggleSelectAll(pool, pageSymbols);
    expect(p.picked.value.map(t => t.symbol)).toEqual(["A", "B"]);
    expect(ElMessage.warning).toHaveBeenCalledWith(
      expect.stringContaining("剩余额度只够再选 2 只")
    );
  });

  it("额度封顶只勾上一部分 ⇒ 本页是半选态（全选框不画成「未选中」）", () => {
    const p = useAlertTargetPicker(() => quota(8, 10)); // 还剩 2，本页 3 只
    p.toggleSelectAll(pool, pageSymbols);
    expect(p.picked.value.map(t => t.symbol)).toEqual(["A", "B"]);
    // 半选：一部分勾上、但没全选 —— 全选框靠它显示 indeterminate
    expect(p.partiallyPickedOf(pageSymbols)).toBe(true);
    expect(p.allPickedOf(pageSymbols)).toBe(false);
  });

  it("一只没勾 / 全勾满 都不算半选（半选只在「部分」时成立）", () => {
    const p = useAlertTargetPicker(() => quota(0, 10));
    expect(p.partiallyPickedOf(pageSymbols)).toBe(false);

    p.toggleSelectAll(pool, pageSymbols);
    expect(p.partiallyPickedOf(pageSymbols)).toBe(false);

    p.toggle(target("B")); // 取消一只 ⇒ 回到半选
    expect(p.partiallyPickedOf(pageSymbols)).toBe(true);
  });

  it("页签为空时点全选什么也不做（不炸、不提示）", () => {
    const p = useAlertTargetPicker(() => quota(0, 10));
    p.toggleSelectAll([], []);
    expect(p.picked.value).toHaveLength(0);
    expect(ElMessage.warning).not.toHaveBeenCalled();
  });

  it("额度已用光（room=0）：说「最多可选 N 只」，不说「只够再选 0 只」", () => {
    // 复现路径：额度 10 条、本页 3 只 → 全选只勾上 2 只（半选）→ 再点一次。
    // 此时 allPickedOf=false（本页没全勾上）⇒ 走增量补齐、room=0。
    const p = useAlertTargetPicker(() => quota(8, 10));
    p.toggleSelectAll(pool, pageSymbols);
    expect(p.partiallyPickedOf(pageSymbols)).toBe(true);

    vi.mocked(ElMessage.warning).mockClear();
    p.toggleSelectAll(pool, pageSymbols);
    expect(p.picked.value.map(t => t.symbol)).toEqual(["A", "B"]);
    const said = vi.mocked(ElMessage.warning).mock.calls[0]?.[0] ?? "";
    expect(said).toContain("本次最多可选 2 只");
    // 「只够再选 0 只」是绕口令：一个字都没选中，念出来还像给了额度
    expect(said).not.toContain("只够再选 0 只");
  });
});
