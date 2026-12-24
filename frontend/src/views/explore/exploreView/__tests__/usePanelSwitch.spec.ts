/**
 * 探市页档位映射的回归网（#980 拆分自 views/explore/index.vue）。
 *
 * 这两条规则原先藏在组件里，出错时都很安静：`?view=` 写错会白屏或错档、
 * ←/→ 在首尾不循环会让键盘用户卡住。抽成纯函数后逐条钉住。
 */

import { describe, expect, it } from "vitest";

import {
  FOCUS_ANCHORS,
  PANEL_HINTS,
  PANEL_TABS,
  nextTabIndex,
  normalizePanel,
  resolveFocus
} from "../usePanelSwitch";

describe("normalizePanel：?view= → 档位", () => {
  it("认识的档位原样透传", () => {
    expect(normalizePanel("overview")).toBe("overview");
    expect(normalizePanel("detail")).toBe("detail");
    expect(normalizePanel("etf")).toBe("etf");
    expect(normalizePanel("fundpool")).toBe("fundpool");
    expect(normalizePanel("blackhorse")).toBe("blackhorse");
  });

  it("旧 ?view=emotion 链接回落到深度档（内容已并入，不留死链）", () => {
    expect(normalizePanel("emotion")).toBe("detail");
  });

  it("overview 与缺失值都落回概览", () => {
    expect(normalizePanel("overview")).toBe("overview");
    expect(normalizePanel(undefined)).toBe("overview");
    expect(normalizePanel("")).toBe("overview");
  });

  it("未知值不报错、不白屏，一律回概览（URL 是用户可改的）", () => {
    expect(normalizePanel("nonsense")).toBe("overview");
    expect(normalizePanel(["detail"])).toBe("overview");
    expect(normalizePanel(123)).toBe("overview");
  });
});

describe("nextTabIndex：ARIA tabs 的键盘导航", () => {
  const len = PANEL_TABS.length;

  it("→ 逐个右移", () => {
    expect(nextTabIndex("ArrowRight", 0, len)).toBe(1);
    expect(nextTabIndex("ArrowRight", 1, len)).toBe(2);
    expect(nextTabIndex("ArrowRight", 2, len)).toBe(3);
  });

  it("→ 在末项循环回首项", () => {
    expect(nextTabIndex("ArrowRight", len - 1, len)).toBe(0);
  });

  it("← 在首项循环到末项", () => {
    expect(nextTabIndex("ArrowLeft", 0, len)).toBe(len - 1);
    expect(nextTabIndex("ArrowLeft", len - 1, len)).toBe(len - 2);
  });

  it("Home / End 直达首尾", () => {
    expect(nextTabIndex("Home", 2, len)).toBe(0);
    expect(nextTabIndex("End", 0, len)).toBe(len - 1);
  });

  it("Enter / Space / 其它键返回 -1（交给按钮原生 click，不重复切换）", () => {
    expect(nextTabIndex("Enter", 0, len)).toBe(-1);
    expect(nextTabIndex(" ", 0, len)).toBe(-1);
    expect(nextTabIndex("Tab", 0, len)).toBe(-1);
  });
});

describe("resolveFocus：?focus= → 深度档区块锚点（场景融合）", () => {
  it("两个已知 focus 值映射到深度档的正确锚点", () => {
    expect(resolveFocus("emotion")).toEqual({
      panel: "detail",
      anchorId: "industry-emotion-anchor"
    });
    expect(resolveFocus("asset")).toEqual({
      panel: "detail",
      anchorId: "asset-overview-anchor"
    });
  });

  it("锚点 id 与实际 DOM id 一致（FOCUS_ANCHORS 是单一来源）", () => {
    expect(
      Object.values(FOCUS_ANCHORS)
        .map(t => t.anchorId)
        .sort()
    ).toEqual(["asset-overview-anchor", "industry-emotion-anchor"]);
  });

  it("未知值 / 缺失值返回 null，不报错不白屏（URL 用户可改）", () => {
    expect(resolveFocus(undefined)).toBeNull();
    expect(resolveFocus("")).toBeNull();
    expect(resolveFocus("nonsense")).toBeNull();
    expect(resolveFocus(["emotion"])).toBeNull();
  });
});

describe("档位常量", () => {
  it("顺序即 Tab 顺序：概览 → 深度 → 国家队ETF → 基金池优选 → 黑马候选（行业情绪已并入深度）", () => {
    expect(PANEL_TABS.map(t => t.key)).toEqual([
      "overview",
      "detail",
      "etf",
      "fundpool",
      "blackhorse"
    ]);
    expect(PANEL_TABS[3].label).toBe("优选基金池");
    expect(PANEL_TABS[4].label).toBe("黑马候选");
  });

  it("每档都有提示文案，且 Tab 与提示的 key 集合一致", () => {
    expect(Object.keys(PANEL_HINTS).sort()).toEqual(
      PANEL_TABS.map(t => t.key).sort()
    );
    PANEL_TABS.forEach(t =>
      expect(PANEL_HINTS[t.key].length).toBeGreaterThan(0)
    );
  });

  it("基金池优选档的提示点明客观榜单与只读定位", () => {
    expect(PANEL_HINTS.fundpool).toContain("榜单");
    expect(PANEL_HINTS.fundpool).toContain("仅供查看");
  });

  it("黑马候选档的提示点明年化口径与季度刷新定位", () => {
    expect(PANEL_HINTS.blackhorse).toContain("任期年化回报");
    expect(PANEL_HINTS.blackhorse).toContain("季度刷新");
  });
});
