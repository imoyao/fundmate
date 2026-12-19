/**
 * 「我的交易记录 / 清仓轮次」门控口径（#2104，源 GitHub imoyao/fundmate#3783）。
 *
 * 钉的是**缺省语义**：字段可选且可为 null，`undefined` 不是「买过」——
 * 真按 falsy 意外为假，下一次把三元写松（`!== false` / `?? true`）就会
 * 让未登录用户在详情页看到一张「暂无交易记录」空卡（把未知说成没有）。
 */
import { describe, it, expect } from "vitest";
import { showsMyHistory } from "../productHistoryGate";

describe("showsMyHistory：交易历史 / 清仓轮次的共同门控", () => {
  it("has_history=true → 渲染（持有中 / 已清仓）", () => {
    expect(showsMyHistory({ has_history: true })).toBe(true);
  });

  it("has_history=false → 不渲染（从未买过）", () => {
    expect(showsMyHistory({ has_history: false })).toBe(false);
  });

  it("has_history=null → 不渲染（未登录 = 未知，不是「没有」）", () => {
    expect(showsMyHistory({ has_history: null })).toBe(false);
  });

  it("字段缺失 → 不渲染（旧后端未下发 = 未知）", () => {
    expect(showsMyHistory({})).toBe(false);
  });

  it("只看 has_history，不被 has_position 带偏（清仓用户）", () => {
    // 清仓用户：has_position=false 但 has_history=true —— 必须渲染
    expect(showsMyHistory({ has_position: false, has_history: true })).toBe(
      true
    );
    // 反向：持有中但 has_history 缺失（旧后端）仍不渲染，不猜
    expect(showsMyHistory({ has_position: true })).toBe(false);
  });
});
