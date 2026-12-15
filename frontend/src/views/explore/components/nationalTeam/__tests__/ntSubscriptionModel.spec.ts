/**
 * 关注类别选择判据：钉住「空数组 = 全部核心类」这一后端契约在 UI 上的展开。
 *
 * 回归来源（2026-12-15 用户实测）：抽屉默认全选（payload 为空数组），
 * 点击某一类想取消它，旧实现把该类 push 进空数组 ⇒ 界面上其余 5 类全灭，
 * 看起来就是「点一个把全部都取消了」。
 */
import { describe, expect, it } from "vitest";

import {
  effectiveCategoryIds,
  toggleCategorySelection
} from "../ntSubscriptionModel";

const ALL = ["hs300", "sz50", "csi500", "csi1000", "gem", "star50"];

describe("effectiveCategoryIds：空数组展开为全选", () => {
  it("payload 为空 ⇒ 6 类全部展示为选中", () => {
    expect(effectiveCategoryIds([], ALL)).toEqual(ALL);
  });

  it("payload 非空 ⇒ 按用户选择展示", () => {
    expect(effectiveCategoryIds(["hs300", "gem"], ALL)).toEqual([
      "hs300",
      "gem"
    ]);
  });
});

describe("toggleCategorySelection：单点只影响被点的那一类", () => {
  it("默认全选时点某一类 ⇒ 只去掉它，其余 5 类仍选中", () => {
    const next = toggleCategorySelection([], "hs300", ALL);
    expect(next).not.toContain("hs300");
    expect(next).toHaveLength(5);
    expect(next).toEqual(["sz50", "csi500", "csi1000", "gem", "star50"]);
  });

  it("部分选中时点未选类 ⇒ 加入", () => {
    expect(toggleCategorySelection(["hs300"], "gem", ALL)).toEqual([
      "hs300",
      "gem"
    ]);
  });

  it("部分选中时点已选类 ⇒ 去掉", () => {
    expect(toggleCategorySelection(["hs300", "gem"], "hs300", ALL)).toEqual([
      "gem"
    ]);
  });

  it("最后一类不允许取消（空数组会被后端当成「全部」）", () => {
    expect(toggleCategorySelection(["gem"], "gem", ALL)).toEqual(["gem"]);
  });

  it("重新选满全部 ⇒ 归一化为空数组，与默认契约一致", () => {
    expect(
      toggleCategorySelection(
        ["sz50", "csi500", "csi1000", "gem", "star50"],
        "hs300",
        ALL
      )
    ).toEqual([]);
  });

  it("类别清单未加载时不凭空造选择", () => {
    expect(toggleCategorySelection([], "hs300", [])).toEqual([]);
  });
});
