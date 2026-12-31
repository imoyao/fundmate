import { beforeEach, describe, expect, it, vi } from "vitest";
import { ElMessage } from "element-plus";
import type { WatchlistGroup } from "@/api/watchlist";
import { reorderWatchlistGroups } from "@/api/watchlist";
import { keyboardTarget, moveItem } from "../groupOrder";
import { useGroupOrder } from "../useGroupOrder";

vi.mock("@/api/watchlist", () => ({
  reorderWatchlistGroups: vi.fn()
}));

vi.mock("element-plus", () => ({
  ElMessage: { success: vi.fn(), error: vi.fn() }
}));

const g = (id: number, name: string, is_system = false) =>
  ({
    id,
    name,
    color: "#888888",
    is_system,
    count: 0
  }) as WatchlistGroup;

const sys = {
  key: "all",
  label: "全部",
  name: "全部",
  color: null,
  is_system: true,
  count: 3
} as WatchlistGroup;

/** 系统分组在前 + 三个自定义分组 a/b/c */
const source = () => [sys, g(11, "a"), g(12, "b"), g(13, "c")];

function mount() {
  const changed = vi.fn();
  const vm = useGroupOrder(source, changed);
  return { ...vm, changed };
}

beforeEach(() => {
  vi.mocked(reorderWatchlistGroups).mockReset();
  vi.mocked(ElMessage.error).mockReset();
});

describe("groupOrder 纯函数", () => {
  it("moveItem：把元素移到目标位置，不改原数组", () => {
    const src = [1, 2, 3, 4];
    expect(moveItem(src, 0, 2)).toEqual([2, 3, 1, 4]);
    expect(src).toEqual([1, 2, 3, 4]);
  });

  it("moveItem：Home/End 越界自动收敛；原地不动返回原引用", () => {
    const src = [1, 2, 3];
    expect(moveItem(src, 2, 0)).toEqual([3, 1, 2]);
    expect(moveItem(src, 0, 99)).toEqual([2, 3, 1]);
    expect(moveItem(src, 1, 1)).toBe(src);
    expect(moveItem(src, 9, 0)).toBe(src);
  });

  it("keyboardTarget：↑↓ 一位，Home/End 首尾", () => {
    expect(keyboardTarget(1, "up", 3)).toBe(0);
    expect(keyboardTarget(1, "down", 3)).toBe(2);
    expect(keyboardTarget(1, "home", 3)).toBe(0);
    expect(keyboardTarget(0, "end", 3)).toBe(2);
  });
});

describe("useGroupOrder：顺序状态与落库", () => {
  it("只取自定义分组进入可排序列表（系统分组不参与排序）", () => {
    const vm = mount();
    expect(vm.customIds.value).toEqual([11, 12, 13]);
  });

  it("applyOrder：乐观更新 → 落库成功 → 触发 groups-changed", async () => {
    vi.mocked(reorderWatchlistGroups).mockResolvedValue({
      data: null,
      message: "ok"
    } as never);
    const vm = mount();
    const ok = await vm.applyOrder([13, 11, 12]);
    expect(ok).toBe(true);
    expect(vm.customIds.value).toEqual([13, 11, 12]);
    expect(reorderWatchlistGroups).toHaveBeenCalledWith([13, 11, 12]);
    expect(vm.changed).toHaveBeenCalledTimes(1);
    expect(vm.saving.value).toBe(false);
  });

  it("applyOrder：落库失败 → 回滚原顺序 + 用户可见提示（不静默吞掉）", async () => {
    vi.mocked(reorderWatchlistGroups).mockRejectedValue(new Error("500"));
    const vm = mount();
    const ok = await vm.applyOrder([13, 11, 12]);
    expect(ok).toBe(false);
    expect(vm.customIds.value).toEqual([11, 12, 13]);
    expect(vm.changed).not.toHaveBeenCalled();
    expect(ElMessage.error).toHaveBeenCalledWith("排序保存失败，已恢复原顺序");
    expect(vm.saving.value).toBe(false);
  });

  it("applyOrder：入参与当前列表不一一对应时拒绝（防丢分组），不发请求", async () => {
    const vm = mount();
    expect(await vm.applyOrder([11, 12])).toBe(false);
    expect(await vm.applyOrder([11, 12, 13, 99])).toBe(false);
    expect(await vm.applyOrder([11, 11, 12])).toBe(false);
    expect(reorderWatchlistGroups).not.toHaveBeenCalled();
    expect(vm.customIds.value).toEqual([11, 12, 13]);
  });

  it("moveByKeyboard：移动成功播报新位置并落库", async () => {
    vi.mocked(reorderWatchlistGroups).mockResolvedValue({
      data: null,
      message: "ok"
    } as never);
    const vm = mount();
    const ok = await vm.moveByKeyboard(0, 2, "a");
    expect(ok).toBe(true);
    expect(vm.customIds.value).toEqual([12, 13, 11]);
    expect(vm.announce.value).toContain("已移到第 3 位");
  });

  it("moveByKeyboard：已在首位/末位时明确播报「位置未变」，不发请求", async () => {
    const vm = mount();
    expect(await vm.moveByKeyboard(0, 0, "a")).toBe(false);
    expect(vm.announce.value).toContain("已在最前，位置未变");
    expect(await vm.moveByKeyboard(2, 2, "c")).toBe(false);
    expect(vm.announce.value).toContain("已在最后，位置未变");
    expect(reorderWatchlistGroups).not.toHaveBeenCalled();
  });
});
