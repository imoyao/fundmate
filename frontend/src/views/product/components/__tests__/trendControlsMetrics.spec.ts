/**
 * 走势卡工具栏的置灰判据（#2171 后续：工具栏位置稳定化）。
 *
 * ## WHY 有这份文件
 *
 * 这排控件（区间 / 价格-业绩 / K线-折线 / 买卖点 / 统一大小 / 历轮 / 经理任期）原来按
 * **当前态** `v-if` 装卸，切一次口径整排左移、取消勾选又少两枚——用户得追着鼠标找按钮。
 * 改成「能力稳定则恒渲染、不可用则置灰」之后，**「是否渲染」直接看能力，「为什么不可用」
 * 才是这份测试钉的东西**：文案写歪（写成一段机制解释）或判据写反（业绩口径下不置灰，
 * 于是可点却什么都不发生）都算回归。
 *
 * ⚠️ 模板层的「恒渲染」没有 DOM 断言兜底（本仓无 jsdom / `@vue/test-utils`）。
 * 这条边界是明说的：纯函数只保证原因与可用性，控件不消失靠
 * `trendSection/TrendSectionControls.vue` 头注释里的对照表 + review。
 */
import { describe, it, expect } from "vitest";
import {
  SUB_TOGGLE_GREYED_WITHOUT_MARKERS,
  VIEW_GREYED_UNDER_RETURN,
  markersSubToggleDisabledReason,
  viewToggleDisabledReason
} from "../trendControlsMetrics";

describe("视图切换器（K线 / 折线）的置灰判据", () => {
  it("净值口径 + 有 K 线能力 → 可用（空串）", () => {
    expect(
      viewToggleDisabledReason({ candleCapable: true, basis: "nav" })
    ).toBe("");
  });

  it("业绩口径 → 置灰，且原因指向「没有 K 线」", () => {
    const reason = viewToggleDisabledReason({
      candleCapable: true,
      basis: "return"
    });
    expect(reason).toBe(VIEW_GREYED_UNDER_RETURN);
    expect(reason).toContain("K 线");
  });

  it("没有 K 线能力（场外基金 / 指数）→ 空串：调用方不渲染，不给矛盾文案", () => {
    expect(
      viewToggleDisabledReason({ candleCapable: false, basis: "return" })
    ).toBe("");
    expect(
      viewToggleDisabledReason({ candleCapable: false, basis: "nav" })
    ).toBe("");
  });
});

describe("统一大小 / 历轮的置灰判据", () => {
  it("母开关勾着 → 可用（空串）", () => {
    expect(markersSubToggleDisabledReason({ showMarkers: true })).toBe("");
  });

  it("母开关没勾 → 置灰，且给的是可执行的下一步（去勾「买卖点」）", () => {
    const reason = markersSubToggleDisabledReason({ showMarkers: false });
    expect(reason).toBe(SUB_TOGGLE_GREYED_WITHOUT_MARKERS);
    expect(reason).toContain("买卖点");
  });
});

describe("文案形态", () => {
  /**
   * 置灰原因是**悬停一句**，不是机制说明（`frontend/design.md`「反 AI 味」与
   * 「口径说明放哪儿：问号悬停，不进页面正文」）。钉一条硬边界：两句话都短于 20 字，
   * 防止以后被写成「业绩口径下 y 轴是收益率序列，而 K 线需要 OHLC 四个价位……」。
   */
  it("两句原因都短于 20 字（悬停一句，不是解释段）", () => {
    expect(VIEW_GREYED_UNDER_RETURN.length).toBeLessThan(20);
    expect(SUB_TOGGLE_GREYED_WITHOUT_MARKERS.length).toBeLessThan(20);
  });
});
