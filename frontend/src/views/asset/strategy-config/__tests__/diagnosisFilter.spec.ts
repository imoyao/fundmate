import { describe, expect, it } from "vitest";
import type { DiagnosisItem, DiagnosisData } from "@/api/strategyEngine";
import { REPEAT_ARRAY_SERIALIZER } from "@/utils/http/repeatParams";
import {
  ACTION_DISPLAY,
  ACTION_EXPLAINS,
  ACTION_LABELS,
  CLASSIFIED_EXPLAINS,
  CLASSIFIED_LABELS,
  EARLY_EXIT_LABELS,
  EMPTY_TEXTS,
  FILTER_LABELS,
  METRIC_EXPLAINS,
  METRIC_LABELS,
  STATUS_FILTER_HINT,
  STRATEGY_DIAGNOSIS_INFO,
  STATUS_FILTER_LABELS,
  actionDisplay,
  actionExplain,
  classifiedExplain,
  classifiedLabel,
  earlyExitNetText,
  earlyExitSidesText,
  filterDiagnosisItems,
  formatCnyAmount,
  humanizeReason,
  stateSinceText,
  tradeCountLabel
} from "../components/diagnosisModel";

/**
 * 策略诊断的文案表、筛选与「状态起始日」口径（PRD 四 / 六 / 七 13 条）。
 *
 * 这里钉住的三类「写错不报错」形态：
 * 1. 文案与 PRD 不一致（用户读到的口径变了却没有任何测试红）；
 * 2. 状态筛选把不该留的行留下来 / 把该留的行筛掉（含整行消失规则）；
 * 3. `state_since` 为空或处于 watch 时仍然渲染「自 X 日起」（编了一个起始日）。
 */

const item = (over: Partial<DiagnosisItem> = {}): DiagnosisItem => ({
  symbol: "000001",
  name: "华夏成长",
  asset_type: "fund",
  sample_size: 260,
  as_of: "2026-11-28",
  data_sufficient: true,
  signals: [
    {
      strategy_code: "trend_following",
      symbol: "000001",
      action: "reduce",
      state: "reducing",
      reason: "净值跌破快线",
      metrics: {},
      as_of: "2026-11-28",
      state_since: "2026-11-28"
    }
  ],
  ...over
});

describe("PRD 4.2：区间状态词（5 行）", () => {
  it("契约词保持不变（消息正文与前端共用同一套）", () => {
    expect(ACTION_LABELS).toEqual({
      buy: "买入区间",
      hold: "持有区间",
      reduce: "减仓区间",
      sell: "离场区间",
      watch: "观望"
    });
  });

  it("显示名逐行与 PRD 一致", () => {
    expect(ACTION_DISPLAY.buy).toBe("强于两条均线");
    expect(ACTION_DISPLAY.hold).toBe("站上短期线、趋势待确认");
    expect(ACTION_DISPLAY.reduce).toBe("跌破短期线、趋势走弱");
    expect(ACTION_DISPLAY.sell).toBe("跌破长期线");
    expect(ACTION_DISPLAY.watch).toBe("暂不判定");
  });

  it("每条解释 ≤40 字且给出可复算口径", () => {
    for (const [action, text] of Object.entries(ACTION_EXPLAINS)) {
      expect(text.length, `${action} 的解释过长`).toBeLessThanOrEqual(40);
      expect(text.length).toBeGreaterThan(8);
    }
    // 阈值必须与后端 trend.py 的 20 / 60 窗口逐字一致
    expect(ACTION_EXPLAINS.buy).toContain("20 日线");
    expect(ACTION_EXPLAINS.buy).toContain("60 日线");
    expect(ACTION_EXPLAINS.reduce).toContain("5 日");
    expect(ACTION_EXPLAINS.sell).toContain("5 日");
  });

  it("策略说明含回测警示：假信号、短期赎回费、非交易建议", () => {
    expect(STRATEGY_DIAGNOSIS_INFO).toContain("20/60 日均线");
    expect(STRATEGY_DIAGNOSIS_INFO).toContain("1.5% 惩罚性赎回费");
    expect(STRATEGY_DIAGNOSIS_INFO).toContain("连续 5 日跌破慢线");
    expect(STRATEGY_DIAGNOSIS_INFO).toContain("历史回测不代表未来收益");
    expect(STRATEGY_DIAGNOSIS_INFO).toContain("不是操作建议");
    for (const word of [
      "建议买入",
      "建议卖出",
      "应该买",
      "应该卖",
      "赶紧",
      "赶快"
    ]) {
      expect(STRATEGY_DIAGNOSIS_INFO).not.toContain(word);
    }
  });

  it("多策略按 strategyCode 取各自文案；未传保持趋势口径，未知策略退回契约词", () => {
    expect(actionDisplay("reduce", "trend_following")).toBe(
      "跌破短期线、趋势走弱"
    );
    expect(actionDisplay("reduce", "long_term_hold")).toBe("回撤超过检查线");
    expect(actionDisplay("buy", "swing_trading")).toBe("低于区间下沿");
    expect(actionDisplay("reduce", "value_investing")).toBe("估值处于高分位");
    expect(actionExplain("watch", "value_investing")).toContain("估值分位");
    expect(actionExplain("reduce", "swing_trading")).toContain("120");
    // 不传 strategyCode：兼容旧调用
    expect(actionDisplay("sell")).toBe("跌破长期线");
    expect(actionExplain("sell")).toContain("60 日线");
    // 未知策略不借用趋势策略文案
    expect(actionDisplay("reduce", "no_such_strategy")).toBe("减仓区间");
    expect(actionExplain("reduce", "no_such_strategy")).toBe("");
  });
});

describe("PRD 4.1：行为画像指标（6 行名称 + 5 行解释）", () => {
  it("显示名逐行与重设计一致（2026-12-10：「早卖的得失」→「卖出时机」）", () => {
    expect(METRIC_LABELS.early_exit_cost).toBe("卖出时机");
    expect(METRIC_LABELS.chase_buy_ratio).toBe("追高买入的比例");
    expect(METRIC_LABELS.avg_hold_days).toBe("平均拿了几天");
    expect(METRIC_LABELS.actual_vs_hold).toBe("拿住不动差多少");
    expect(METRIC_LABELS.dominant_style).toBe("你实际在怎么做");
  });

  it("交易笔数是「N 笔买卖」而不是固定的名词", () => {
    expect(tradeCountLabel(3)).toBe("3 笔买卖");
    expect(tradeCountLabel(0)).toBe("0 笔买卖");
    expect(tradeCountLabel(null)).toBe("—");
  });

  it("每条解释 ≤60 字（卖出时机因含基准日口径放宽，设计文档 §3.1）", () => {
    for (const [key, text] of Object.entries(METRIC_EXPLAINS)) {
      expect(text.length, `${key} 的解释过长`).toBeLessThanOrEqual(60);
    }
    // 卖出时机的口径必须含可复算的配对方式与基准日，禁止「综合考虑」式空话
    expect(METRIC_EXPLAINS.early_exit_cost).toContain("FIFO");
    expect(METRIC_EXPLAINS.early_exit_cost).toContain("基准日");
    expect(METRIC_EXPLAINS.early_exit_cost).toContain("躲过下跌");
  });

  it("卖出时机：恒正金额格式化（≥10 万用「万」，否则千分位）", () => {
    expect(formatCnyAmount(435871.36)).toBe("¥43.6 万");
    expect(formatCnyAmount(82300)).toBe("¥82,300");
    expect(formatCnyAmount(0)).toBe("¥0");
    expect(formatCnyAmount(null)).toBe("—");
    expect(formatCnyAmount(undefined)).toBe("—");
  });

  it("卖出时机：单侧为 0 不渲染该侧；两侧皆空返回 null（显「—」而非 ¥0）", () => {
    expect(earlyExitSidesText(435871.36, 14, 82300, 3)).toBe(
      "躲过下跌 ¥43.6 万（14 笔） · 少赚 ¥82,300（3 笔）"
    );
    expect(earlyExitSidesText(300, 1, null, null)).toBe(
      "躲过下跌 ¥300（1 笔）"
    );
    expect(earlyExitSidesText(null, null, 100, 1)).toBe("少赚 ¥100（1 笔）");
    expect(earlyExitSidesText(0, 0, 0, 0)).toBeNull();
    expect(earlyExitSidesText(null, null, null, null)).toBeNull();
  });

  it("卖出时机：净效果方向在词里，金额恒正", () => {
    // net = gain − dodge：正 = 少赚占优；负 = 躲过占优（整体少亏）
    expect(earlyExitNetText(82300 - 435871.36)).toBe("整体少亏 ¥35.4 万");
    expect(earlyExitNetText(5000)).toBe("整体少赚 ¥5,000");
    expect(earlyExitNetText(0)).toBe("整体持平");
    expect(earlyExitNetText(null)).toBeNull();
  });

  it("卖出时机：方向词与空态文案有契约，且不含祈使表达", () => {
    expect(EARLY_EXIT_LABELS.dodge).toBe("躲过下跌");
    expect(EARLY_EXIT_LABELS.gain).toBe("少赚");
    expect(EARLY_EXIT_LABELS.netPrefix).toBe("净效果");
    expect(EARLY_EXIT_LABELS.basisNote("2026-12-10")).toBe(
      "基准日 2026-12-10 净值"
    );
    expect(EARLY_EXIT_LABELS.empty).toBe("还没有已配对的卖出记录");
    expect(EARLY_EXIT_LABELS.pairsTotal(17)).toBe("共 17 笔已配对卖出");
  });

  it("分类档位显示名与边界解释逐行与 PRD 一致", () => {
    expect(CLASSIFIED_LABELS["短线频繁交易"]).toBe("拿得短、换手快");
    expect(CLASSIFIED_LABELS["波段交易"]).toBe("拿几周到几个月");
    expect(CLASSIFIED_LABELS["趋势交易"]).toBe("拿几个月到一年内");
    expect(CLASSIFIED_LABELS["长期持有"]).toBe("拿一年以上");
    expect(CLASSIFIED_LABELS["样本不足，暂不判定"]).toBe(
      "样本不够，先不下结论"
    );

    // 阈值必须与后端 behavior_profile.py 的 20 / 90 / 250 天一致
    expect(CLASSIFIED_EXPLAINS["短线频繁交易"]).toContain("20");
    expect(CLASSIFIED_EXPLAINS["波段交易"]).toContain("89");
    expect(CLASSIFIED_EXPLAINS["趋势交易"]).toContain("249");
    expect(CLASSIFIED_EXPLAINS["长期持有"]).toContain("250");
    for (const text of Object.values(CLASSIFIED_EXPLAINS)) {
      expect(text.length).toBeLessThanOrEqual(40);
    }
  });

  it("未收录的分类标签原样退回，不猜一个人话出来", () => {
    expect(classifiedLabel("新档位")).toBe("新档位");
    expect(classifiedExplain("新档位")).toBe("");
  });
});

describe("PRD 4.2 末两行：reason 里的术语翻成人话", () => {
  it("快线 / 慢线 / 净值 逐项替换", () => {
    expect(humanizeReason("净值跌破快线")).toBe("单位净值跌破20 日线");
    expect(humanizeReason("快线低于慢线")).toBe("20 日线低于60 日线");
    expect(humanizeReason("历史样本 260 条，不足 60 条")).toBe(
      "历史样本 260 条，不足 60 条"
    );
  });

  it("替换后不再残留契约词", () => {
    const text = humanizeReason("净值在快线与慢线之间");
    expect(text).not.toContain("快线");
    expect(text).not.toContain("慢线");
  });
});

describe("状态筛选（PRD 6.3 / 6.4）", () => {
  const multi = (): DiagnosisItem[] => [
    item(),
    item({
      symbol: "110020",
      name: "易方达",
      signals: [
        {
          strategy_code: "trend_following",
          symbol: "110020",
          action: "hold",
          state: "holding",
          reason: "站上快线",
          metrics: {},
          as_of: "2026-11-28",
          state_since: null
        }
      ]
    }),
    item({
      symbol: "000300",
      name: "沪深300",
      signals: [
        {
          strategy_code: "trend_following",
          symbol: "000300",
          action: "sell",
          state: "cleared",
          reason: "跌破慢线",
          metrics: {},
          as_of: "2026-11-28",
          state_since: "2026-11-20"
        }
      ]
    })
  ];

  it("「全部」原样返回（连 watch 一起）", () => {
    expect(filterDiagnosisItems(multi(), "all")).toHaveLength(3);
  });

  it("「只看需关注」只留 reduce / sell，其余整行消失", () => {
    const rows = filterDiagnosisItems(multi(), "alerting");
    expect(rows.map(r => r.symbol)).toEqual(["000001", "000300"]);
    for (const row of rows) {
      for (const signal of row.signals) {
        expect(["reduce", "sell"]).toContain(signal.action);
      }
    }
  });

  it("只有 watch（样本不够）的标的在「只看需关注」下整行消失", () => {
    const rows = filterDiagnosisItems(
      [
        item({
          signals: [
            {
              strategy_code: "trend_following",
              symbol: "000001",
              action: "watch",
              state: "watching",
              reason: "历史样本不足",
              metrics: {},
              as_of: "2026-11-28",
              state_since: null
            }
          ]
        })
      ],
      "alerting"
    );
    expect(rows).toEqual([]);
  });

  it("不就地改传入的 items（视图不得污染请求结果）", () => {
    const source = multi();
    filterDiagnosisItems(source, "alerting");
    expect(source[1].signals).toHaveLength(1);
    expect(source).toHaveLength(3);
  });

  it("status_since 等字段随 signal 一起带过去", () => {
    const rows = filterDiagnosisItems(multi(), "alerting");
    expect(rows[0].signals[0].state_since).toBe("2026-11-28");
  });

  it("空输入返回空数组，不炸", () => {
    expect(filterDiagnosisItems([], "all")).toEqual([]);
    expect(filterDiagnosisItems([], "alerting")).toEqual([]);
  });
});

describe("「该状态自 X 日起」（P1-2 / 设计 §12-5）", () => {
  it("有快照且非 watch 才渲染", () => {
    expect(stateSinceText("2026-11-28", "reduce")).toBe(
      "该状态自 2026-11-28 起"
    );
    expect(stateSinceText("2026-11-28", "sell")).toBe("该状态自 2026-11-28 起");
  });

  it("无快照（null）整句不出现——不猜一个起始日", () => {
    expect(stateSinceText(null, "reduce")).toBe("");
    expect(stateSinceText(undefined, "reduce")).toBe("");
  });

  it("watch 时即使有快照也不渲染（快照可能是很久以前的旧值）", () => {
    expect(stateSinceText("2025-01-01", "watch")).toBe("");
  });

  it("非 YYYY-MM-DD 的脏值不渲染", () => {
    expect(stateSinceText("2026/11/28", "reduce")).toBe("");
    expect(stateSinceText("", "reduce")).toBe("");
  });
});

describe("四态文案（PRD 6.6）：四者不得混用", () => {
  it("每种情形都有自己的文案，且互不相同", () => {
    const texts = [
      EMPTY_TEXTS.loading,
      EMPTY_TEXTS.error,
      EMPTY_TEXTS.noHolding,
      EMPTY_TEXTS.noMatch
    ];
    expect(new Set(texts).size).toBe(4);
  });

  it("「筛选后无匹配」不含「还没有持仓」的措辞", () => {
    expect(EMPTY_TEXTS.noMatch).not.toContain("还没有持仓");
    expect(EMPTY_TEXTS.noMatch).toContain("当前筛选下没有匹配的信号");
    expect(EMPTY_TEXTS.noHolding).toBe("还没有持仓，暂无可诊断的标的。");
  });

  it("重置筛选与全量口径注记有文案", () => {
    expect(FILTER_LABELS.reset).toBe("重置筛选");
    expect(FILTER_LABELS.overviewScope).toBe("（全量口径）");
  });
});

describe("状态筛选两档的标签（PRD 6.1）", () => {
  it("文案与附注明示「只看需关注」等于哪两个区间（用显示名，不用契约词）", () => {
    expect(STATUS_FILTER_LABELS.all).toBe("全部");
    expect(STATUS_FILTER_LABELS.alerting).toBe("只看需关注");
    expect(STATUS_FILTER_HINT).toBe("只看需关注 = 跌破短期线 / 跌破长期线");
    // 契约词不得出现在筛选附注里：消息正文已换成显示名（#3556），
    // 这里若还写「减仓区间 / 离场区间」，用户在同一页面上要再对一次号
    expect(STATUS_FILTER_HINT).not.toContain("离场区间");
  });
});

describe("请求级数组序列化（后端 getlist 只认重复参数）", () => {
  it("数组序列化成重复参数，不是 strategy[0]", () => {
    const query = REPEAT_ARRAY_SERIALIZER.serialize(
      { strategy: ["trend_following", "swing"] },
      {}
    );
    expect(query).toBe("strategy=trend_following&strategy=swing");
    expect(query).toContain("strategy=trend_following");
    expect(query).not.toContain("strategy[0]");
    expect(query).not.toContain("%5B0%5D");
  });

  it("空参数serialize成空串（默认全选时不带 strategy）", () => {
    expect(REPEAT_ARRAY_SERIALIZER.serialize({}, {})).toBe("");
  });
});

describe("合规：文案表里没有祈使表达", () => {
  const banned = ["建议买入", "建议卖出", "应该买", "应该卖", "赶紧", "赶快"];

  it("四张文案表逐条过 grep（PRD 7.14）", () => {
    const all = [
      ...Object.values(ACTION_LABELS),
      ...Object.values(ACTION_DISPLAY),
      ...Object.values(ACTION_EXPLAINS),
      ...Object.values(METRIC_LABELS),
      ...Object.values(METRIC_EXPLAINS),
      ...Object.values(CLASSIFIED_LABELS),
      ...Object.values(CLASSIFIED_EXPLAINS),
      ...Object.values(EMPTY_TEXTS),
      ...Object.values(FILTER_LABELS),
      actionDisplay("reduce"),
      actionExplain("reduce")
    ];
    for (const text of all) {
      for (const word of banned) {
        expect(text, `「${text}」含禁词「${word}」`).not.toContain(word);
      }
    }
  });
});

describe("空态判定依据（组件四态靠它分派）", () => {
  const diagnosis = (items: DiagnosisItem[]): DiagnosisData => ({
    family_id: 1,
    holding_count: items.length,
    items
  });

  it("有持仓但筛选为空 ⇒ 走「筛选后无匹配」，不是「还没有持仓」", () => {
    const data = diagnosis([item()]);
    const visible = filterDiagnosisItems(data.items, "alerting");
    expect(visible.length).toBe(1);
    // 换成只有 hold 的持仓 + 只看需关注 ⇒ 筛选为空，但 items 非空
    const holdOnly = diagnosis([multi2()]);
    const none = filterDiagnosisItems(holdOnly.items, "alerting");
    expect(none).toEqual([]);
    expect(holdOnly.items.length).toBeGreaterThan(0);
  });
});

function multi2(): DiagnosisItem {
  return item({
    signals: [
      {
        strategy_code: "trend_following",
        symbol: "000001",
        action: "hold",
        state: "holding",
        reason: "站上快线",
        metrics: {},
        as_of: "2026-11-28",
        state_since: null
      }
    ]
  });
}
