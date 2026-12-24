/**
 * fundfof「汪汪队跟踪」第三源的纯逻辑：
 *  · sliceDay   —— 时间机器取某日切片（全页联动的基础）
 *  · zLevel     —— |z| 分级（正常/关注/异动/极端）
 *  · compositeLabel —— 综合指数文案
 *  · deriveAnomalies —— 从服务端 z 序列归并历史异动事件（相邻同向合并 / 锚点命中）
 *
 * fixture 用真实 dashboard 结构裁出的 6 日小样本，含申购异动段、赎回异动段、锚点、空值。
 */
import { describe, expect, it } from "vitest";
import fixture from "./fixtures_fundfof.json";
import {
  compositeLabel,
  deriveAnomalies,
  sliceDay,
  zLevel
} from "../fundfofSources";
import type { NtFundfofDashboard } from "@/types/nationalTeam";

const d = fixture as unknown as NtFundfofDashboard;

describe("sliceDay", () => {
  it("按下标取到该日 7 类（样本 3 类）的 z / 净申赎 / 综合指数", () => {
    const s = sliceDay(d, 3);
    expect(s).not.toBeNull();
    expect(s!.date).toBe("2026-12-10");
    expect(s!.composite).toBe(70);
    const csi = s!.categories.find(c => c.id === "csi300")!;
    expect(csi.z).toBe(4);
    expect(csi.inflowYi).toBe(5);
  });

  it("综合指数为 null 的日照样切片，composite 为 null 不造假", () => {
    const s = sliceDay(d, 2)!;
    expect(s.date).toBe("2026-12-09");
    expect(s.composite).toBeNull();
  });

  it("越界下标返回 null（时间机器不会画出不存在的日子）", () => {
    expect(sliceDay(d, -1)).toBeNull();
    expect(sliceDay(d, d.dates.length)).toBeNull();
  });

  it("每一日都产出与类别数相同的信号灯", () => {
    for (let i = 0; i < d.dates.length; i++) {
      expect(sliceDay(d, i)!.categories.length).toBe(d.categories.length);
    }
  });
});

describe("zLevel", () => {
  it("按 |z| 分级，正负对称", () => {
    expect(zLevel(null)).toBe("normal");
    expect(zLevel(0)).toBe("normal");
    expect(zLevel(1.9)).toBe("normal");
    expect(zLevel(-2)).toBe("watch");
    expect(zLevel(2.9)).toBe("watch");
    expect(zLevel(-3)).toBe("anomaly");
    expect(zLevel(5.9)).toBe("anomaly");
    expect(zLevel(-6)).toBe("extreme");
    expect(zLevel(7)).toBe("extreme");
  });
});

describe("compositeLabel", () => {
  it("0-100 映射五档，null 为破折号", () => {
    expect(compositeLabel(null)).toBe("—");
    expect(compositeLabel(70)).toBe("强申购");
    expect(compositeLabel(60)).toBe("偏申购");
    expect(compositeLabel(50)).toBe("中性");
    expect(compositeLabel(40)).toBe("偏赎回");
    expect(compositeLabel(30)).toBe("强赎回");
  });
});

describe("deriveAnomalies", () => {
  it("按 |z|≥3 抓异动段，相邻同向（≤3 日）合并成一条", () => {
    const list = deriveAnomalies(d);
    const buys = list.filter(e => e.categoryId === "csi300");
    // csi300 z: [1,2,3.5,4,1,3.2] → 12-09~12-10 一段(3.5,4)，12-14 单独一段(3.2)
    expect(buys.length).toBe(2);
    const seg1 = buys.find(e => e.start === "2026-12-09")!;
    expect(seg1).toBeDefined();
    expect(seg1.direction).toBe("buy");
    expect(seg1.end).toBe("2026-12-10");
    expect(seg1.days).toBe(2);
    expect(seg1.peakZ).toBe(4);
    expect(seg1.cumYi).toBe(9);
    const seg2 = buys.find(e => e.start === "2026-12-14")!;
    expect(seg2).toBeDefined();
    expect(seg2.peakZ).toBe(3.2);
    expect(seg2.days).toBe(1);
    expect(seg2.cumYi).toBe(3);
  });

  it("赎回方向单独成段，峰值取绝对值", () => {
    const list = deriveAnomalies(d);
    const sell = list.find(e => e.categoryId === "sse50");
    // sse50 z: [0,-1,-2,-3.5,-4,-2] → 12-10~12-11 一段
    expect(sell).toBeDefined();
    expect(sell!.direction).toBe("sell");
    expect(sell!.days).toBe(2);
    expect(sell!.peakZ).toBe(4);
    expect(sell!.cumYi).toBe(-9);
  });

  it("无 |z|≥3 的类别不产出事件（csi500 全 <3）", () => {
    const list = deriveAnomalies(d);
    expect(list.some(e => e.categoryId === "csi500")).toBe(false);
  });

  it("锚点命中：结束日落在锚点窗口内的事件带上 anchor id", () => {
    const list = deriveAnomalies(d);
    // fixture 锚点 A6 覆盖全窗口，所有事件都应命中
    expect(list.length).toBeGreaterThan(0);
    expect(list.every(e => e.anchor === "A6")).toBe(true);
  });

  it("按结束日倒序，且受 limit 限制", () => {
    const list = deriveAnomalies(d, 2);
    expect(list.length).toBeLessThanOrEqual(2);
    for (let i = 1; i < list.length; i++) {
      expect(list[i - 1].end >= list[i].end).toBe(true);
    }
  });
});
