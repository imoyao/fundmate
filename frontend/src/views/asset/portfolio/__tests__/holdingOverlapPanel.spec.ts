/**
 * 持仓重叠度面板纯逻辑的回归网（#2604）。
 *
 * 判据纪律：断言完整行为，不只断言「函数存在」。
 * **本文件钉的是最要命的那条纪律**：「pairs 为空」有三种完全不同的成因，
 * 一律渲染成「重叠 0%」就是**错误安心** —— 用户会以为查过了、结果是零重合。
 * 1. 取数失败（degraded）→ 「暂时取不到」；
 * 2. 可比基金不足 2 只 → 「算不出」；
 * 3. 算出来了且 pairs 为空 → 结论是**确实不重叠**。
 */
import { describe, it, expect } from "vitest";
import {
  countSameSeriesPairs,
  describeBasis,
  describeCaveats,
  describeCoverage,
  describeOverlapFilters,
  describeOverlapLevel,
  describeOverlapTally,
  describePeriodMismatch,
  describeSkipped,
  describeWeakHint,
  describeWeakReason,
  filterAndSortPairs,
  filterWeakPairs,
  formatAmountCents,
  formatCompareMetric,
  formatComparePercentile,
  formatCompareXirr,
  formatJaccard,
  formatWeightedOverlap,
  judgeMetric,
  countWins,
  comparableValue,
  describeDirection,
  CLOSE_RATIO,
  pairKey,
  resolveOverlapPanelState,
  sliceWeakPairs,
  splitOverlapPairs,
  tallyOverlap,
  WEAK_PAGE_SIZE
} from "../holdingOverlapModel";
import type {
  HoldingOverlapData,
  OverlapPair,
  FundCompareData
} from "../holdingOverlapModel";

const pair = (over: Partial<OverlapPair> = {}): OverlapPair => ({
  fund_code_a: "110011",
  fund_name_a: "易方达优质精选",
  report_period_a: "2026Q2",
  fund_code_b: "005827",
  fund_name_b: "易方达蓝筹精选",
  report_period_b: "2026Q2",
  holding_basis: "top10",
  jaccard: 0.42,
  weighted_overlap: 18.6,
  overlap_amount_cents: 18600,
  overlap_level: "watch",
  overlap_reason: "共同重仓 1 只、18.6% 仓位重叠",
  common_holdings: [
    {
      stock_code: "600519",
      stock_name: "贵州茅台",
      ratio_a: 9.8,
      ratio_b: 8.4,
      min_ratio: 8.4
    }
  ],
  ...over
});

const data = (over: Partial<HoldingOverlapData> = {}): HoldingOverlapData => ({
  pairs: [pair()],
  // 矩阵数据面（#2686）在这份单测里不参与断言，给空数组保持类型完整
  funds: [],
  fund_count: 3,
  skipped_basis_mismatch: 0,
  skipped_null_ratio: 0,
  total_market_value_cents: 1_000_000,
  coverage_pct: 82.5,
  uncovered: [],
  duplicate_count: 0,
  weak_count: 0,
  min_overlap_amount_cents: 100000,
  caveats: ["重叠度基于基金定期报告披露的持仓快照，两次报告之间的调仓看不到。"],
  degraded: false,
  source: "fund_holdings",
  ...over
});

describe("重叠度面板状态判定（#2604）", () => {
  it("取数失败时是「暂时取不到」，不是「没有重叠」", () => {
    expect(resolveOverlapPanelState(data({ degraded: true, pairs: [] }))).toBe(
      "degraded"
    );
    expect(resolveOverlapPanelState(null)).toBe("degraded");
  });

  it("可比基金不足 2 只是「算不出」，不是「不重叠」", () => {
    expect(resolveOverlapPanelState(data({ fund_count: 1, pairs: [] }))).toBe(
      "not-computable"
    );
    expect(resolveOverlapPanelState(data({ fund_count: 0, pairs: [] }))).toBe(
      "not-computable"
    );
  });

  it("算出来了且没有共同重仓股，结论才是「确实不重叠」", () => {
    expect(resolveOverlapPanelState(data({ fund_count: 3, pairs: [] }))).toBe(
      "no-overlap"
    );
  });

  it("有重叠对时是「有重叠」", () => {
    expect(resolveOverlapPanelState(data())).toBe("has-pairs");
  });
});

describe("重叠度数值展示（#2604）", () => {
  it("加权口径按百分点展示", () => {
    // 用 18.66 而不是 18.65：后者在 IEEE754 下是 18.64999…，toFixed(1) 得 "18.6"
    expect(formatWeightedOverlap(18.66)).toBe("18.7%");
    expect(formatWeightedOverlap(18.6)).toBe("18.6%");
  });

  it("集合口径从 0~1 转成百分比", () => {
    expect(formatJaccard(0.42)).toBe("42%");
  });

  it("缺失值显示「—」而不是 0", () => {
    expect(formatWeightedOverlap(null)).toBe("—");
    expect(formatJaccard(undefined)).toBe("—");
    expect(formatJaccard(Number.NaN)).toBe("—");
  });

  it("极小正数不渲染成「0.0%」——列在重叠里却显示 0 会自相矛盾", () => {
    // 后端只下发 weighted_overlap > 0 的对，故 0.04 这种值只该显示下限，不该显示 0.0%
    expect(formatWeightedOverlap(0.04)).toBe("<0.1%");
    expect(formatWeightedOverlap(0.05)).toBe("0.1%");
    expect(formatWeightedOverlap(1.24)).toBe("1.2%");
  });
});

describe("重叠度口径说明（#2604）", () => {
  it("披露口径给出中文名", () => {
    expect(describeBasis("full")).toContain("全量");
    expect(describeBasis("top10")).toContain("前十大");
    expect(describeBasis("")).toBe("口径未知");
  });

  it("报告期错配时提示时点差，报告期相同则不提示", () => {
    expect(
      describePeriodMismatch(pair({ report_period_b: "2026Q1" }))
    ).toContain("报告期不同");
    expect(describePeriodMismatch(pair())).toBe("");
  });

  it("覆盖率说明带基金数", () => {
    expect(describeCoverage(data())).toContain("82.5%");
    expect(describeCoverage(data())).toContain("3");
  });

  it("披露口径不同而被跳过的对数要如实说出来", () => {
    const text = describeSkipped(data({ skipped_basis_mismatch: 2 }));
    expect(text).toContain("2");
    expect(text).toContain("披露口径");
  });

  it("占比缺失被排除的行数也要说出来", () => {
    const text = describeSkipped(data({ skipped_null_ratio: 5 }));
    expect(text).toContain("5");
    expect(text).toContain("占比缺失");
  });

  it("没有跳过项时不给空文案", () => {
    expect(describeSkipped(data())).toBe("");
  });
});

describe("配置重复提示（#866）", () => {
  it("duplicate 显示「配置重复」，watch 显示「需留意」，low 不占版面", () => {
    expect(describeOverlapLevel(pair({ overlap_level: "duplicate" }))).toEqual({
      label: "配置重复",
      tone: "danger"
    });
    expect(describeOverlapLevel(pair({ overlap_level: "watch" }))).toEqual({
      label: "需留意",
      tone: "warning"
    });
    expect(describeOverlapLevel(pair({ overlap_level: "low" }))).toBeNull();
  });

  it("同一基金的不同份额不得显示成「配置重复」", () => {
    // 同一只基金的 A/C 份额持仓逐行相同 ⇒ 算出来必然近 100% 重叠。
    // 若标成「配置重复」，用户会去卖掉本来正常持有的份额。
    const badge = describeOverlapLevel(pair({ overlap_level: "same-series" }));
    expect(badge?.label).not.toContain("配置重复");
    expect(badge?.label).toContain("份额");
    expect(badge?.tone).toBe("info");
  });

  it("汇总按档位分开计数，份额重复不被算成配置重复", () => {
    const chips = describeOverlapTally(
      data({
        pairs: [
          pair({ overlap_level: "duplicate" }),
          pair({ overlap_level: "same-series" }),
          pair({ overlap_level: "low" })
        ]
      })
    );
    const byKey = Object.fromEntries(chips.map(chip => [chip.key, chip.count]));
    expect(byKey.duplicate).toBe(1);
    expect(byKey.sameSeries).toBe(1);
    expect(byKey.weak).toBe(1);
    // 没有 watch 就不占一个「0」位置——空档位只会让汇总条变长
    expect(byKey.watch).toBeUndefined();
  });

  it("份额重复的对数可单独统计（不混进配置重复）", () => {
    const payload = data({
      pairs: [
        pair({ overlap_level: "duplicate" }),
        pair({ overlap_level: "same-series" }),
        pair({ overlap_level: "same-series" })
      ]
    });
    expect(countSameSeriesPairs(payload)).toBe(2);
  });
});

describe("分档：小仓位进弱提醒而不是消失（#866 追加）", () => {
  it("trivial 不进要点列表，也不贴「配置重复」标签", () => {
    // 实测场景：一只投 ¥0.53、一只投 ¥19,404，weighted 86.5%。
    // 比例上是重复，但重复的只有 4 毛 6；贴标签就是把噪音贴回第一屏。
    expect(describeOverlapLevel(pair({ overlap_level: "trivial" }))).toBeNull();
    expect(describeOverlapLevel(pair({ overlap_level: "low" }))).toBeNull();
  });

  it("金额格式化保留小额精度，大额加千分位", () => {
    expect(formatAmountCents(0)).toBe("¥0");
    expect(formatAmountCents(46)).toBe("¥0.46"); // 四舍五入成 ¥0 会像取数缺失
    expect(formatAmountCents(99)).toBe("¥0.99");
    expect(formatAmountCents(1250)).toBe("¥13"); // ≥1 元后取整：精确到分对判断没帮助
    expect(formatAmountCents(727957)).toBe("¥7,280");
    expect(formatAmountCents(null)).toBe("—");
  });

  it("四类计数互斥，加起来正好等于 pairs 条数", () => {
    const payload = data({
      pairs: [
        pair({ overlap_level: "duplicate" }),
        pair({ overlap_level: "duplicate" }),
        pair({ overlap_level: "watch" }),
        pair({ overlap_level: "same-series" }),
        pair({ overlap_level: "low" }),
        pair({ overlap_level: "trivial" })
      ]
    });
    const tally = tallyOverlap(payload);
    expect(tally).toEqual({ duplicate: 2, watch: 1, sameSeries: 1, weak: 2 });
    const total = tally.duplicate + tally.watch + tally.sameSeries + tally.weak;
    expect(total).toBe(payload.pairs.length);
  });

  it("计数从 pairs 现算，不读摘要字段（否则会出现标题与列表不一致）", () => {
    // 后端字段与列表漂移时（缓存/版本错配），页面必须以「看到的列表」为准
    const tally = tallyOverlap(
      data({
        pairs: [
          pair({ overlap_level: "trivial" }),
          pair({ overlap_level: "trivial" })
        ],
        weak_count: 99,
        duplicate_count: 7
      })
    );
    expect(tally.weak).toBe(2);
    expect(tally.duplicate).toBe(0);
  });

  it("弱提醒不混进「配置重复」：那 10 对是 10 对，不是 1827 对", () => {
    const chips = describeOverlapTally(
      data({
        pairs: [
          ...Array.from({ length: 3 }, () =>
            pair({ overlap_level: "duplicate" as const })
          ),
          ...Array.from({ length: 42 }, () =>
            pair({ overlap_level: "trivial" as const })
          )
        ]
      })
    );
    const duplicateChip = chips.find(chip => chip.key === "duplicate");
    const weakChip = chips.find(chip => chip.key === "weak");
    expect(duplicateChip?.count).toBe(3);
    expect(weakChip?.count).toBe(42);
    // 弱提醒是灰档，不能借用「配置重复」的红
    expect(weakChip?.tone).toBe("muted");
  });

  it("只有弱提醒时，汇总里根本不该出现「配置重复」", () => {
    const chips = describeOverlapTally(
      data({
        pairs: Array.from({ length: 9 }, () =>
          pair({ overlap_level: "trivial" as const })
        )
      })
    );
    expect(chips.map(chip => chip.label)).toEqual(["弱提醒"]);
  });

  it("拆堆：要点是 duplicate/watch/same-series，弱提醒是 low/trivial", () => {
    const payload = data({
      pairs: [
        pair({ overlap_level: "duplicate" }),
        pair({ overlap_level: "watch" }),
        pair({ overlap_level: "same-series" }),
        pair({ overlap_level: "low" }),
        pair({ overlap_level: "trivial" }),
        pair({ overlap_level: "trivial" })
      ]
    });
    const { primary, weak } = splitOverlapPairs(payload);
    expect(primary.map(p => p.overlap_level)).toEqual([
      "duplicate",
      "watch",
      "same-series"
    ]);
    // 弱提醒**保留**而不是丢弃：用户想核对「我是不是买重了」时必须找得到
    expect(weak.map(p => p.overlap_level)).toEqual([
      "low",
      "trivial",
      "trivial"
    ]);
  });

  it("缺数据时不崩，两堆都是空", () => {
    expect(splitOverlapPairs(null)).toEqual({ primary: [], weak: [] });
    expect(tallyOverlap(null)).toEqual({
      duplicate: 0,
      watch: 0,
      sameSeries: 0,
      weak: 0
    });
  });

  it("弱提醒说明同时交代「为什么降档」和「怎么看全部」", () => {
    const hint = describeWeakHint("¥1,000");
    expect(hint).toContain("¥1,000"); // 分档线来自后端，前端不另写一个数
    expect(hint).toContain("观察仓");
    expect(hint).toContain("折叠");
    expect(hint).toContain("查看"); // 折叠 ≠ 藏起来，必须告诉用户能看到
  });

  it("low 没有后端理由时补一句兜底，否则用户不知道它为什么在这", () => {
    expect(
      describeWeakReason(
        pair({
          overlap_level: "low",
          overlap_reason: "",
          weighted_overlap: 6.4
        })
      )
    ).toBe("重合 6.4%，未达「需留意」的仓位线");
    // 后端给了理由就原样用——它比前端拼的更准（含触发点）
    expect(
      describeWeakReason(
        pair({
          overlap_reason: "重叠 94.8% 但重复投入约 ¥12，低于 ¥1,000，仅作弱提醒"
        })
      )
    ).toContain("仅作弱提醒");
  });

  it("筛选命中基金代码或名称，大小写不敏感", () => {
    const weak = [
      pair({ fund_code_a: "012414", fund_name_a: "招商中证白酒C" }),
      pair({ fund_code_a: "017513", fund_name_a: "广发北证50C" }),
      pair({ fund_code_a: "161725", fund_name_a: "招商中证白酒A" }),
      pair({ fund_code_a: "000001", fund_name_a: "华夏上证50ETF" })
    ];
    expect(filterWeakPairs(weak, "白酒").map(p => p.fund_code_a)).toEqual([
      "012414",
      "161725"
    ]);
    expect(filterWeakPairs(weak, "017513").map(p => p.fund_code_a)).toEqual([
      "017513"
    ]);
    expect(filterWeakPairs(weak, "etf").map(p => p.fund_code_a)).toEqual([
      "000001"
    ]);
    // 空关键词 = 不筛选（返回全量，而不是空数组）
    expect(filterWeakPairs(weak, "   ")).toHaveLength(4);
  });

  it("分页：默认一页 50 条，剩余条数如实报", () => {
    // 真实库 1817 对弱提醒：全量渲染 = 几千个 <li>，标签页会僵住
    const weak = Array.from({ length: 120 }, () =>
      pair({ overlap_level: "trivial" as const })
    );
    const first = sliceWeakPairs(weak, WEAK_PAGE_SIZE);
    expect(first.visible).toHaveLength(WEAK_PAGE_SIZE);
    expect(first.remaining).toBe(70);
    expect(first.hasMore).toBe(true);

    const all = sliceWeakPairs(weak, 120);
    expect(all.visible).toHaveLength(120);
    expect(all.remaining).toBe(0);
    expect(all.hasMore).toBe(false);

    // 加载数超过总数也不能越界报负数
    const over = sliceWeakPairs(weak, 200);
    expect(over.visible).toHaveLength(120);
    expect(over.remaining).toBe(0);
  });
});

describe("口径声明（#866 换手率约束）", () => {
  it("原样透传后端的口径声明", () => {
    const caveats = describeCaveats(
      data({ caveats: ["持仓是快照", "高换手基金失真"] })
    );
    expect(caveats).toEqual(["持仓是快照", "高换手基金失真"]);
  });

  it("空串项被滤掉，不渲染空行", () => {
    expect(describeCaveats(data({ caveats: ["有内容", "   ", ""] }))).toEqual([
      "有内容"
    ]);
  });

  it("缺字段时返回空数组而不是崩", () => {
    expect(describeCaveats(null)).toEqual([]);
  });
});

describe("条目 key（拆分组件后主列表与弱提醒区共用）", () => {
  it("用基金代码拼接而不是名称或下标", () => {
    // 名称会带「A」「C」后缀且会变；下标在筛选后会串位，展开状态会跟错行
    expect(pairKey(pair())).toBe("110011-005827");
    expect(
      pairKey(pair({ fund_name_a: "换个名字", fund_name_b: "再换" }))
    ).toBe("110011-005827");
  });

  it("同一对基金反过来仍是两条（A↔B 与 B↔A 各自一条）", () => {
    const ab = pairKey(pair({ fund_code_a: "110011", fund_code_b: "005827" }));
    const ba = pairKey(pair({ fund_code_a: "005827", fund_code_b: "110011" }));
    expect(ab).not.toBe(ba);
  });
});

describe("分档筛选与重复金额排序（#3702 一期）", () => {
  const mixed = () =>
    data({
      pairs: [
        pair({
          fund_code_a: "a",
          fund_code_b: "b",
          overlap_level: "duplicate",
          overlap_amount_cents: 100
        }),
        pair({
          fund_code_a: "c",
          fund_code_b: "d",
          overlap_level: "watch",
          overlap_amount_cents: 900
        }),
        pair({
          fund_code_a: "e",
          fund_code_b: "f",
          overlap_level: "same-series",
          overlap_amount_cents: 500
        }),
        pair({
          fund_code_a: "g",
          fund_code_b: "h",
          overlap_level: "low",
          overlap_amount_cents: 50
        })
      ]
    });

  it("同一基金份额独立成档，不混进配置重复", () => {
    const options = describeOverlapFilters(mixed());
    expect(options.find(item => item.key === "sameSeries")?.count).toBe(1);
    expect(options.find(item => item.key === "duplicate")?.count).toBe(1);
    const sameSeries = filterAndSortPairs(mixed().pairs, "sameSeries");
    expect(sameSeries).toHaveLength(1);
    expect(sameSeries[0].overlap_level).toBe("same-series");
    expect(filterAndSortPairs(mixed().pairs, "duplicate")).toHaveLength(1);
  });

  it("弱提醒档含 low/trivial，不含其余三档", () => {
    const weak = filterAndSortPairs(mixed().pairs, "weak");
    expect(weak).toHaveLength(1);
    expect(weak[0].overlap_level).toBe("low");
  });

  it("筛选后仍以重复投入金额为第一排序键", () => {
    expect(
      filterAndSortPairs(mixed().pairs, "all").map(
        item => item.overlap_amount_cents
      )
    ).toEqual([900, 500, 100, 50]);
  });
});

describe("1:1 对比展示口径（#3702 一期）", () => {
  it("XIRR 算不出时一律「—」，绝不画成 0.00%", () => {
    expect(
      formatCompareXirr({
        xirr: null,
        xirr_reason: "insufficient_cashflows",
        cashflow_count: 1
      })
    ).toBe("—");
    expect(
      formatCompareXirr({
        xirr: 0,
        xirr_reason: "no_solution",
        cashflow_count: 3
      })
    ).toBe("—");
    expect(
      formatCompareXirr({ xirr: 0, xirr_reason: null, cashflow_count: 0 })
    ).toBe("—");
    expect(
      formatCompareXirr({ xirr: 0, xirr_reason: null, cashflow_count: 2 })
    ).toBe("0.00%");
    expect(
      formatCompareXirr({
        xirr: 0.0823,
        xirr_reason: null,
        cashflow_count: 5
      })
    ).toBe("8.23%");
  });

  it("绝对指标与同类分位缺数都显示「—」", () => {
    expect(formatCompareMetric(null, true)).toBe("—");
    expect(formatCompareMetric(1.2, false)).toBe("1.20");
    expect(formatCompareMetric(-3.45, true)).toBe("-3.45%");
    expect(formatComparePercentile(95)).toBe("同类前 5%");
    expect(formatComparePercentile(undefined)).toBe("—");
  });
});

describe("1:1 对比优劣判定（重设计 #3702）", () => {
  it("按方向判：越高越好时大者胜，越低越好时小者胜", () => {
    expect(judgeMetric(-3.86, -18.46, true)).toBe("a"); // 收益：−3.86 优于 −18.46
    expect(judgeMetric(6.44, 22.94, false)).toBe("a"); // 波动：越小越好
    expect(judgeMetric(22.94, 6.44, false)).toBe("b");
  });

  it("回撤存负数：越接近 0 越优，方向表给 true 照样成立", () => {
    expect(judgeMetric(-14.41, -53.18, true)).toBe("a");
    expect(judgeMetric(-53.18, -14.41, true)).toBe("b");
  });

  it("相对差小于 5% 标「接近」，不把噪音说成谁更好", () => {
    // 夏普 −0.87 vs −0.83：相对差 4.6% < 5%，不该选边
    expect(judgeMetric(-0.87, -0.83, true)).toBe("close");
    expect(judgeMetric(1.0, 1.04, true)).toBe("close");
    expect(CLOSE_RATIO).toBe(0.05);
    // 刚好越线则选边（5.66% > 5%，1.06 更大 ⇒ 越大越好时 b 胜）
    expect(judgeMetric(1.0, 1.06, true)).toBe("b");
  });

  it("缺数一律不可用，绝不拿 null/NaN 当 0 判胜负", () => {
    expect(judgeMetric(null, 1, true)).toBe("unavailable");
    expect(judgeMetric(1, undefined, false)).toBe("unavailable");
    expect(judgeMetric(Number.NaN, 1, true)).toBe("unavailable");
  });

  it("相等标接近", () => {
    expect(judgeMetric(2, 2, true)).toBe("close");
    expect(judgeMetric(0, 0, false)).toBe("close");
  });

  it("方向文案对应高低", () => {
    expect(describeDirection(true)).toContain("越高越好");
    expect(describeDirection(false)).toContain("越低越好");
    expect(describeDirection(undefined)).toContain("越高越好"); // 缺省按越大越好
  });

  const compareData = (
    over: Partial<FundCompareData> = {}
  ): FundCompareData => ({
    scope: "家庭",
    fund_type_ids: [7, 7],
    same_type: true,
    comparison_basis: "absolute",
    metric_directions: {
      annual_return: true,
      annual_volatility: false,
      sharpe: true
    },
    funds: [
      {
        fund_code: "000001",
        risk: {
          as_of: "2026-06-30",
          fund_type_id: 7,
          window_label: "近3年",
          sample_points: 100,
          basis: "acc_nav",
          metrics: {
            annual_return: -3.86,
            annual_volatility: 22.94,
            sharpe: -0.87
          }
        },
        peer_percentiles: {},
        xirr: { xirr: null, xirr_reason: "no_cashflow", cashflow_count: 0 }
      },
      {
        fund_code: "000002",
        risk: {
          as_of: "2026-06-30",
          fund_type_id: 7,
          window_label: "近3年",
          sample_points: 100,
          basis: "acc_nav",
          metrics: {
            annual_return: -18.46,
            annual_volatility: 6.44,
            sharpe: -0.83
          }
        },
        peer_percentiles: {},
        xirr: { xirr: null, xirr_reason: "no_cashflow", cashflow_count: 0 }
      }
    ],
    caveats: [],
    xirr_note: "",
    ...over
  });

  it("胜出计数：close 不计入任何一方", () => {
    const wins = countWins(compareData(), [
      "annual_return",
      "annual_volatility",
      "sharpe"
    ]);
    // A 收益胜、B 波动胜、夏普接近
    expect(wins).toEqual({ a: 1, b: 1, close: 1 });
  });

  it("同类比绝对值，跨类改比分位（分位已归一越大越好）", () => {
    const abs = comparableValue(compareData(), 0, "annual_return");
    expect(abs).toBe(-3.86);
    const percentileData = compareData({
      comparison_basis: "percentile",
      funds: [
        {
          ...compareData().funds[0],
          peer_percentiles: { annual_return: 30 }
        },
        {
          ...compareData().funds[1],
          peer_percentiles: { annual_return: 85 }
        }
      ]
    });
    expect(comparableValue(percentileData, 0, "annual_return")).toBe(30);
    expect(comparableValue(percentileData, 1, "annual_return")).toBe(85);
    // 分位口径下同一行方向一致：85 胜 30
    expect(
      judgeMetric(
        comparableValue(percentileData, 0, "annual_return"),
        comparableValue(percentileData, 1, "annual_return"),
        true
      )
    ).toBe("b");
  });
});
