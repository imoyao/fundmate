/**
 * 温度计卡片能力降级测试（#3571）。
 *
 * 钉的核心是「空图有解释」：能力声明（has_history / zone_scheme）必须决定
 * UI 形态，而不是靠 trend 空数组猜——本轮 #3568 空趋势图、#3570 伪档位
 * 都是没有能力声明导致长期静默。
 */
import { describe, it, expect } from "vitest";
import type { ThermometerCard } from "@/api/thermometers";
import {
  boundNamesText,
  flatGrouped,
  groupCards,
  historyDisplayText,
  percentileText,
  sparkPoints,
  toneOf
} from "../thermometerDisplay";

const card = (over: Partial<ThermometerCard> = {}): ThermometerCard => ({
  key: "x",
  name: "测试温度",
  group: "broad",
  group_name: "大盘",
  description: "",
  signal: "",
  unit: "°",
  link: "",
  has_history: true,
  zone_scheme: "generic",
  bindable: false,
  value: 50,
  level: "中温",
  zone: "中温",
  zone_range: "40~60",
  as_of: "2026-12-10",
  percentile: null,
  history_days: 30,
  history_from: "2026-10-01",
  delta_30d: null,
  trend: [40, 45, 50],
  bound: { count: 0, names: [] },
  extra: {},
  ...over
});

describe("historyDisplayText 能力降级", () => {
  it("无历史指标：显示「无历史」而非空白", () => {
    const c = card({ has_history: false, trend: [] });
    expect(historyDisplayText(c)).toBe("无历史");
    expect(percentileText(c)).toBe("无历史");
  });

  it("声明有历史但 trend 不足 2 点：历史暂不可用（不是「无历史」）", () => {
    expect(historyDisplayText(card({ trend: [] }))).toBe("历史暂不可用");
    expect(historyDisplayText(card({ trend: [50] }))).toBe("历史暂不可用");
  });

  it("可画时不返回文案（组件据此画 spark）", () => {
    expect(historyDisplayText(card({ trend: [40, 50] }))).toBeNull();
  });

  it("兼容后端旧 extra.no_history 标记", () => {
    expect(historyDisplayText(card({ extra: { no_history: true } }))).toBe(
      "无历史"
    );
  });
});

describe("sparkPoints", () => {
  it("无历史/单点不产出点串（空图有文案兜底）", () => {
    expect(sparkPoints([])).toBe("");
  });
});

/**
 * 视觉权重判据（#3585）：无数据的卡不该比有数据的卡更抢眼。
 *
 * 截图实测：红利温度（value=null）仍带温度色左边框，与「暂无数据」文案
 * 自相矛盾；同屏里它成了最醒目的一张。
 */
describe("toneOf 无值边界", () => {
  it("value=null ⇒ none，即便 level 写成「暂无数据」、zone 为空串", () => {
    const c = card({ value: null, zone: "", level: "暂无数据" });
    expect(toneOf(c)).toBe("none");
  });

  it("有值仍按五档映射（不因新增分支改变旧行为）", () => {
    expect(toneOf(card({ zone: "超高温" }))).toBe("high");
    expect(toneOf(card({ zone: "高温" }))).toBe("high");
    expect(toneOf(card({ zone: "超低温" }))).toBe("low");
    expect(toneOf(card({ zone: "中温" }))).toBe("mid");
  });

  it("0 是有效温度：value=0 不能走无值分支", () => {
    expect(toneOf(card({ value: 0, zone: "超低温" }))).toBe("low");
  });
});

/**
 * 分组渲染（#3585 矩阵改版后续）：一屏 3 张「大盘」各自标组名，读者拿不到「同类」信号。
 * 组次序必须跟随后端返回，而不是前端写死一份 broad/theme/emotion/bond 清单——
 * 否则后端新增组时前端会静默漏渲染。
 */
describe("groupCards 分段", () => {
  it("按后端首现顺序聚合，不重排组", () => {
    const groups = groupCards([
      card({ key: "a", group: "theme", group_name: "主题" }),
      card({ key: "b", group: "broad", group_name: "大盘" }),
      card({ key: "c", group: "theme", group_name: "主题" })
    ]);
    expect(groups.map(g => g.key)).toEqual(["theme", "broad"]);
    expect(groups.map(g => g.name)).toEqual(["主题", "大盘"]);
    expect(groups[0].cards.map(c => c.key)).toEqual(["a", "c"]);
  });

  it("空输入不产出空段（不渲染空标题）", () => {
    expect(groupCards([])).toEqual([]);
  });

  it("每张卡只出现一次（分段不能复制或丢卡）", () => {
    const cards = [
      card({ key: "a", group: "broad" }),
      card({ key: "b", group: "emotion" }),
      card({ key: "c", group: "broad" })
    ];
    const flat = groupCards(cards).flatMap(g => g.cards);
    expect(flat).toHaveLength(cards.length);
    expect(new Set(flat.map(c => c.key)).size).toBe(cards.length);
  });
});

/**
 * 单栅格摊平（#3586）：分组从「版式边界」降级为「组首卡角标 + 同组高亮」。
 * 判据是三条易错边界：卡不丢不重、每组恰好一个角标、角标跟随组首而不是首张卡。
 */
describe("flatGrouped 摊平", () => {
  const input = [
    card({ key: "a", group: "broad", group_name: "大盘" }),
    card({ key: "b", group: "broad", group_name: "大盘" }),
    card({ key: "c", group: "bond", group_name: "债性" })
  ];

  it("摊平后每张卡恰好一次，顺序沿用分组结果", () => {
    const flat = flatGrouped(input);
    expect(flat.map(f => f.card.key)).toEqual(["a", "b", "c"]);
  });

  it("每组只有第一张带组名，其余为空判据", () => {
    const flat = flatGrouped(input);
    expect(flat.map(f => f.isGroupFirst)).toEqual([true, false, true]);
    expect(flat.map(f => f.groupName)).toEqual(["大盘", "大盘", "债性"]);
  });

  it("空输入不产出任何「组首卡」", () => {
    expect(flatGrouped([])).toEqual([]);
  });
});

/**
 * 产品名截断（#3585 矩阵改版后续）：后端 names 只保留前 3 只，count 才是全量。
 * 用 names.length 当总数会把「32 只」说成「3 只」——这是错的数字，不是粗糙。
 */
describe("boundNamesText 截断", () => {
  it("单只给全名（不需要「等 1 只」）", () => {
    expect(boundNamesText(1, ["华夏红利混合"])).toBe("华夏红利混合");
  });

  it("多只用 count 而非 names.length", () => {
    expect(
      boundNamesText(32, ["华夏红利混合", "易方达蓝筹精选", "招商中证红利"])
    ).toBe("华夏红利混合 等 32 只");
  });

  it("无绑定返回空串（卡内另有「未绑定产品」文案兜底）", () => {
    expect(boundNamesText(0, [])).toBe("");
  });
});
