/**
 * 「本周信号」的展示口径与挂载位置守卫。
 *
 * 为什么钉位置：数据源 /api/market/qiangungun-signal/ 是**市场级**周度观点
 * （非组合专属、非数值指标），却曾挂在投顾组合详情页——每个投顾组合都重复
 * 渲染同一张与组合无关的卡，而同源的「本周值得投」「股债性价比」都在探市
 * 深度档。2026-12-25 迁入探市深度档并登记页内导航锚点；这里防它再被挂回
 * 组合详情，也防锚点漏登记。
 */
import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  hasWeeklySignal,
  weeklySignalPeriod,
  weeklySignalView
} from "../weeklySignalMetrics";
import type { QiangungunSignalData } from "@/api/market";

const read = (rel: string) =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

function signal(
  patch: Partial<QiangungunSignalData> = {}
): QiangungunSignalData {
  return {
    updated_at: "2026-12-25",
    title: null,
    abstract: null,
    synthesize_view: null,
    departure_date: null,
    current_work_day: null,
    end_date: null,
    param: {},
    source: "qiangungun_signal",
    ...patch
  };
}

describe("weeklySignalMetrics：只渲染有值项", () => {
  it("正文取综述优先、回退摘要，都空返回空串", () => {
    expect(
      weeklySignalView(signal({ synthesize_view: "综述", abstract: "摘要" }))
    ).toBe("综述");
    expect(weeklySignalView(signal({ abstract: "摘要" }))).toBe("摘要");
    expect(weeklySignalView(signal())).toBe("");
    expect(weeklySignalView(null)).toBe("");
  });

  it("周期起止日期都齐才拼区间，不拿半截日期编区间", () => {
    expect(
      weeklySignalPeriod(
        signal({ departure_date: "2026-12-21", end_date: "2026-12-25" })
      )
    ).toBe("2026-12-21 — 2026-12-25");
    expect(weeklySignalPeriod(signal({ departure_date: "2026-12-21" }))).toBe(
      ""
    );
    expect(weeklySignalPeriod(signal({ end_date: "2026-12-25" }))).toBe("");
    expect(weeklySignalPeriod(null)).toBe("");
  });

  it("标题或正文至少一项有值才渲染数据卡", () => {
    expect(hasWeeklySignal(signal({ title: "标题" }))).toBe(true);
    expect(hasWeeklySignal(signal({ synthesize_view: "综述" }))).toBe(true);
    expect(hasWeeklySignal(signal())).toBe(false);
    expect(hasWeeklySignal(null)).toBe(false);
  });
});

describe("本周信号位置：在探市深度档，不在投顾组合详情", () => {
  const panel = read("../ExploreDetailPanel.vue");
  const toc = read("../../exploreView/ExploreDetailToc.vue");
  const advisorSection = read(
    "../../../product/components/ProductAdvisorSection.vue"
  );

  it("深度档挂载并带 nav-signal 锚点", () => {
    expect(panel).toContain(
      'import ExploreWeeklySignalPanel from "./ExploreWeeklySignalPanel.vue"'
    );
    expect(panel).toContain('<ExploreWeeklySignalPanel id="nav-signal" />');
  });

  it("页内导航登记 nav-signal → 本周信号", () => {
    expect(toc).toContain('"nav-signal": "本周信号"');
  });

  it("投顾组合详情不再引用本周信号卡", () => {
    expect(advisorSection).not.toContain("AdvisorWeeklySignal");
  });

  it("旧组件文件已移除（不留两份实现）", () => {
    expect(
      existsSync(
        new URL(
          "../../../product/components/advisorSection/AdvisorWeeklySignal.vue",
          import.meta.url
        )
      )
    ).toBe(false);
  });
});
