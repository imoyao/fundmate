/**
 * 探市概览「国家队ETF」锚点卡的展示口径测试（2026-12-15 概览 L0 改版）。
 *
 * 四种形态逐态钉死（docs/design/explore-overview-l0-v2.md §五 验收判据）：
 * - 异动态：类别 + 方向 + z + 档位徽章，红=护盘 / 绿=减持（红涨绿跌）；
 * - 未及阈值（|z|<3）：显示数值但不判异动，结论行「无显著异动」，无徽章；
 * - 缓存缺失（data=null）：引导空态，不白屏；
 * - 请求失败（failed=true）：与缺失同走引导空态。
 */
import { describe, expect, it } from "vitest";
import { buildNtOverviewCardView } from "@/views/explore/components/nationalTeam/ntOverviewModel";
import type { NtSignalOverview } from "@/api/ntSignal";

function overview(
  top: NtSignalOverview["top_mover"],
  maxLevel: NtSignalOverview["max_level"]
): NtSignalOverview {
  return { signal_date: "2026-12-12", top_mover: top, max_level: maxLevel };
}

describe("国家队ETF锚点卡 · 异动态", () => {
  it("护盘（buy，z=+3.2）→ 红色数值 + P2 红 tone + 「沪深300 护盘」结论", () => {
    const v = buildNtOverviewCardView(
      overview(
        { category: "hs300", name: "沪深300", direction: "buy", z: 3.2 },
        "P2"
      ),
      false
    );
    expect(v.value).toBe("+3.2");
    expect(v.valueColor).toBe("var(--color-rise-ink)");
    expect(v.levelLabel).toBe("P2");
    expect(v.levelTone).toBe("high");
    expect(v.conclusion).toBe("沪深300 护盘 z=+3.2");
    expect(v.ariaLabel).toContain("点击进入国家队ETF档");
  });

  it("减持（sell，z=-6.5）→ 绿色数值 + P1 绿 tone + 「中证500 减持」结论", () => {
    const v = buildNtOverviewCardView(
      overview(
        { category: "csi500", name: "中证500", direction: "sell", z: -6.5 },
        "P1"
      ),
      false
    );
    expect(v.value).toBe("-6.5");
    expect(v.valueColor).toBe("var(--color-fall-ink)");
    expect(v.levelLabel).toBe("P1");
    expect(v.levelTone).toBe("low");
    expect(v.conclusion).toBe("中证500 减持 z=-6.5");
  });
});

describe("国家队ETF锚点卡 · 未及异动阈值（|z|<3）", () => {
  it("有数值无徽章，结论行区分「无显著异动」", () => {
    const v = buildNtOverviewCardView(
      overview(
        { category: "hs300", name: "沪深300", direction: "buy", z: 2.5 },
        null
      ),
      false
    );
    expect(v.value).toBe("+2.5");
    expect(v.levelLabel).toBe("");
    expect(v.levelTone).toBe("");
    expect(v.conclusion).toBe("无显著异动（|z|<3）");
  });
});

describe("国家队ETF锚点卡 · 空态", () => {
  it("缓存缺失（null）→ 引导语，主数值空（MetricCard 显示 --）", () => {
    const v = buildNtOverviewCardView(null, false);
    expect(v.value).toBeNull();
    expect(v.levelLabel).toBe("");
    expect(v.conclusion).toBe("进入档位查看");
  });

  it("请求失败 → 数据暂不可用引导，同样不白屏", () => {
    const v = buildNtOverviewCardView(null, true);
    expect(v.conclusion).toBe("数据暂不可用，进入档位查看");
  });
});
