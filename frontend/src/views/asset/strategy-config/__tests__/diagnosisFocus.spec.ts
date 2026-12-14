import { describe, expect, it } from "vitest";
import {
  FOCUS_LABELS,
  focusNote,
  parseFocusQuery
} from "../components/diagnosisModel";

/**
 * 深链 query 解析与提示文案（#3557）。
 *
 * 这两条是「用户点开消息后，页面能不能自己对准」的判据：
 * - 解析错 ⇒ 筛不到、或筛到别的策略（静默错口径，页面上看不出原因）；
 * - 文案错 ⇒ 用户看到「信号变少了」却没有解释（PRD §6.2 明确反对的形态）。
 */

describe("parseFocusQuery", () => {
  it("正常 query → 焦点对象", () => {
    expect(
      parseFocusQuery({ symbol: "011452", strategy: "trend_following" })
    ).toEqual({ symbol: "011452", strategy: "trend_following" });
  });

  it("只有一侧也能成立", () => {
    expect(parseFocusQuery({ strategy: "trend_following" })).toEqual({
      symbol: null,
      strategy: "trend_following"
    });
    expect(parseFocusQuery({ symbol: "011452" })).toEqual({
      symbol: "011452",
      strategy: null
    });
  });

  it("数组只取第一个（一个提醒只指向一只标的，取第二个等于高亮错行）", () => {
    expect(
      parseFocusQuery({ symbol: ["011452", "000300"], strategy: ["a", "b"] })
    ).toEqual({ symbol: "011452", strategy: "a" });
  });

  it("空串 / 全空白 / 无相关参数 → null（不渲染提示条）", () => {
    expect(parseFocusQuery({})).toBeNull();
    expect(parseFocusQuery({ symbol: "", strategy: "" })).toBeNull();
    expect(parseFocusQuery({ symbol: "   " })).toBeNull();
    expect(parseFocusQuery({ other: "x" })).toBeNull();
  });

  it("非字符串值忽略（不把数字 123 当成标的代码）", () => {
    expect(parseFocusQuery({ symbol: 123 })).toBeNull();
  });

  it("两端空白被裁掉", () => {
    expect(parseFocusQuery({ symbol: " 011452 " })).toEqual({
      symbol: "011452",
      strategy: null
    });
  });
});

describe("focusNote：提示条文案", () => {
  it("无焦点 → null（不是从消息进来的，页面不该多一行说明）", () => {
    expect(focusNote(null, "", true)).toBeNull();
  });

  it("带策略 → 明写只显示这条策略（按注册表中文名）", () => {
    const text = focusNote(
      { symbol: "011452", strategy: "trend_following" },
      "趋势跟踪",
      true
    );
    expect(text).toBe(FOCUS_LABELS.onlyStrategy("趋势跟踪"));
    expect(text).toContain("只显示");
  });

  it("策略名解析不到 → 退回 code，不拼出「只显示「」」", () => {
    const text = focusNote(
      { symbol: null, strategy: "trend_following" },
      "",
      true
    );
    expect(text).toContain("trend_following");
  });

  it("只带标的 → 定位提示，不声称筛选（策略仍是全量）", () => {
    expect(focusNote({ symbol: "011452", strategy: null }, "", true)).toBe(
      FOCUS_LABELS.symbolOnly("011452")
    );
  });

  it("标的已不在列表里 → 先说「当前没有信号」，而不是留一块空白", () => {
    const text = focusNote(
      { symbol: "011452", strategy: "trend_following" },
      "趋势跟踪",
      false
    );
    expect(text).toBe(FOCUS_LABELS.noSignal("011452"));
    expect(text).toContain("没有信号");
  });
});
