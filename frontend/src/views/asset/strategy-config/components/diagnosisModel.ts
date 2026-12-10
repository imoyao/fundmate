import type {
  BehaviorData,
  BehaviorProfile,
  DiagnosisItem,
  EngineStrategyMeta,
  SignalAction
} from "@/api/strategyEngine";

/**
 * 策略诊断卡的翻译与格式化口径（#980 拆分自 `StrategyDiagnosisCard.vue`）。
 *
 * 合规红线：后端 `contracts.py` 与 `allocation.py` 明确禁止「建议买入 / 建议卖出」措辞。
 * `ACTION_LABELS` 只把 action 翻成**区间状态词**（规则落在哪里），不带任何祈使语气；
 * 未收录的 action 原样退回，不猜、不编。
 *
 * 文案唯一出口（PRD 4.3）：**所有中文都在本文件**，组件里不写裸字符串。
 * 改文案必须同改后端 `signal_alerts.ACTION_LABELS`（消息正文用它），
 * 并由 `backend/tests/services/strategy_engine/test_signal_alerts_copy.py` 逐字比对。
 */

/** action → 中性状态词。描述「规则落在哪个区间」，不带任何祈使语气 */
export const ACTION_LABELS: Record<SignalAction, string> = {
  buy: "买入区间",
  hold: "持有区间",
  reduce: "减仓区间",
  sell: "离场区间",
  watch: "观望"
};

/**
 * action → 人话显示名（PRD 4.2）。
 *
 * 与 `ACTION_LABELS` 的分工：后者是**后端契约词**（与消息正文同一套，不能改），
 * 前者是给用户看的名字。页面上显示这一套，`aria` / 消息里仍是契约词。
 */
export const ACTION_DISPLAY: Record<SignalAction, string> = {
  buy: "强于两条均线",
  hold: "站上短期线、趋势待确认",
  reduce: "跌破短期线、长期线上方",
  sell: "跌破长期线",
  watch: "暂不判定"
};

/**
 * action → 一句可复算的解释（≤40 字，PRD 4.2）。
 *
 * 每条都必须给出**可自己验算**的口径或边界，禁止「综合考虑」「结合市场」这类空话。
 */
export const ACTION_EXPLAINS: Record<SignalAction, string> = {
  buy: "净值在 20 日线上，且 20 日线高于 60 日线（趋势成立）",
  hold: "净值回到 20 日线上，但 20 日线仍低于 60 日线",
  reduce: "净值跌破 20 日线，但仍高于 60 日线（走弱）",
  sell: "净值跌破 60 日线，该规则认定原趋势结束",
  watch: "净值样本不足 60 个交易日，不下结论"
};

/** 行为画像指标 → 人话显示名（PRD 4.1）。`trade_count` 见 `tradeCountLabel`（带数字） */
export const METRIC_LABELS = {
  early_exit_cost: "卖出时机",
  chase_buy_ratio: "追高买入的比例",
  avg_hold_days: "平均拿了几天",
  actual_vs_hold: "拿住不动差多少",
  /** 总览横条的「实际行为」标签 */
  dominant_style: "你实际在怎么做",
  trade_count: "买卖笔数"
} as const;

/**
 * 行为画像指标 → 一句可复算的解释（卖出时机按设计文档 §3.1 放宽到 ≤60 字）。
 *
 * 阈值与口径必须与后端 `behavior_profile.py` 逐字一致：分类 20 / 90 / 250 天、
 * 追涨回看 20 个净值日。
 */
export const METRIC_EXPLAINS = {
  early_exit_cost:
    "按买入-卖出 FIFO 配对，逐笔比卖出价与基准日净值：卖后更低=躲过下跌，更高=少赚",
  chase_buy_ratio: "买入日前 20 个净值日上涨的买入笔数 ÷ 全部买入笔数",
  avg_hold_days: "每笔买入到卖出的天数取平均；没卖出的算到今天",
  actual_vs_hold: "账户实际收益率减「每笔买入后拿到今天」的收益率，单位百分点",
  dominant_style: "用你自己的买卖流水反推，与这只标的赚没赚无关",
  trade_count: "买入与卖出流水合计笔数"
} as const;

/**
 * 后端 `classified_label` → 人话显示名（PRD 4.1 后 5 行）。
 *
 * 键是**后端原标签**（不是 code）：后端换 code 不影响这里，换标签则应该被
 * `test_signal_alerts_copy.py` 这类契约测试暴露。未收录原样退回。
 */
export const CLASSIFIED_LABELS: Record<string, string> = {
  短线频繁交易: "拿得短、换手快",
  波段交易: "拿几周到几个月",
  趋势交易: "拿几个月到一年内",
  长期持有: "拿一年以上",
  "样本不足，暂不判定": "样本不够，先不下结论"
};

/** 分类解释（PRD 4.1）：档位边界写清楚，用户能自己复算归类 */
export const CLASSIFIED_EXPLAINS: Record<string, string> = {
  短线频繁交易: "平均持有不到 20 天即归此档（按买卖配对算）",
  波段交易: "平均持有 20～89 天即归此档",
  趋势交易: "平均持有 90～249 天即归此档",
  长期持有: "平均持有 250 天及以上即归此档；没卖出的算到今天",
  "样本不足，暂不判定": "没有可配对的买卖流水，或缺净值数据，暂不分档"
};

/** 状态筛选两档（PRD 6.1） */
export type StatusFilter = "all" | "alerting";

export const STATUS_FILTER_LABELS: Record<StatusFilter, string> = {
  all: "全部",
  alerting: "只看需关注"
};

/** 筛选区附注：明示「只看需关注」到底等于哪些状态 */
export const STATUS_FILTER_HINT = "只看需关注 = 减仓区间 + 离场区间";

/** 筛选区与空态的交互文案 */
export const FILTER_LABELS = {
  strategyPlaceholder: "全部策略",
  reset: "重置筛选",
  /** 总览横条末尾的注记：它恒为全量口径，不随筛选重算（PRD 6.5） */
  overviewScope: "（全量口径）",
  insufficientPill: "样本不够",
  insufficientRow: "这只标的净值点少于 60 个，这一行不给结论"
} as const;

/** 四态文案（PRD 6.6）：**四种情形不得混用**，尤其「筛选后无匹配」≠「还没有持仓」 */
export const EMPTY_TEXTS = {
  loading: "诊断信号加载中…",
  error: "诊断信号加载失败",
  /** 行为画像失败是局部降级：信号列表照常渲染，这句话只出现在横条位置 */
  behaviorUnavailable: "行为画像暂不可用，诊断信号不受影响。",
  noHolding: "还没有持仓，暂无可诊断的标的。",
  noMatch: "当前筛选下没有匹配的信号。可以把状态切回「全部」，或把策略都选上。"
} as const;

/** 「该状态自 X 日起」的前后缀（`state_since` 为 null 时**整句不渲染**） */
export const STATE_SINCE_TEMPLATE = (day: string): string =>
  `该状态自 ${day} 起`;

/**
 * 后端 `reason` 正文里的术语 → 人话（PRD 4.2 末两行）。
 *
 * 为什么在前端做替换：`reason` 是后端**如实陈述**的原文，改成「20 日线」是展示层
 * 的翻译工作，不该反过来要求后端为 UI 措辞背负两套话术。
 * 顺序有意义：必须先把「快线 / 慢线」换掉，再换「净值」——否则替换出来的
 * 「20 日线」不会被二次污染（它不含「净值」），但「净值」出现在前面会先命中。
 */
const REASON_TERMS: ReadonlyArray<readonly [string, string]> = [
  ["快线", "20 日线"],
  ["慢线", "60 日线"],
  ["净值", "单位净值"]
];

/** 把后端 `reason` 里的术语翻成人话（其余原样保留，不做二次加工） */
export function humanizeReason(reason: string): string {
  let text = reason;
  for (const [from, to] of REASON_TERMS) {
    text = text.split(from).join(to);
  }
  // 「单位净值净值」这类叠词只可能来自上游原文本身，不去猜、不去删
  return text;
}

export function actionLabel(action: SignalAction): string {
  return ACTION_LABELS[action] || action;
}

/** 人话显示名；未收录退回契约词，再退回原值 */
export function actionDisplay(action: SignalAction): string {
  return ACTION_DISPLAY[action] || ACTION_LABELS[action] || action;
}

/** 区间解释；未收录退回空串（组件据此不渲染展开按钮） */
export function actionExplain(action: SignalAction): string {
  return ACTION_EXPLAINS[action] || "";
}

/** 后端分类标签 → 人话；未收录原样退回 */
export function classifiedLabel(label: string): string {
  return CLASSIFIED_LABELS[label] || label;
}

/** 分类档位的边界解释；未收录退回空串 */
export function classifiedExplain(label: string): string {
  return CLASSIFIED_EXPLAINS[label] || "";
}

/** 「3 笔买卖」：数字在前、量词在后，避免页面上出现一个孤零零的「笔交易」 */
export function tradeCountLabel(count: number | null | undefined): string {
  if (count === null || count === undefined) return "—";
  return `${count} 笔买卖`;
}

/** 有元信息就显示策略名（人话），否则原样退回 code——不猜、不编 */
export function strategyName(
  strategies: EngineStrategyMeta[] | undefined,
  code: string
): string {
  return strategies?.find(s => s.code === code)?.name || code;
}

/** 按 symbol 建索引，供逐标的渲染时 O(1) 取画像 */
export function buildProfileMap(
  behavior: BehaviorData | null
): Record<string, BehaviorProfile> {
  const map: Record<string, BehaviorProfile> = {};
  for (const profile of behavior?.profiles ?? []) {
    map[profile.symbol] = profile;
  }
  return map;
}

/** 需要关注的动作区间：`减仓 + 离场`（PRD 6.1 的「只看需关注」口径） */
export const ALERT_ACTIONS: ReadonlyArray<SignalAction> = ["reduce", "sell"];

/**
 * 状态筛选（**纯本地**，不发请求，PRD 6.3）。
 *
 * 返回的 item 已把不合档的 signal 摘掉；某个标的的信号被摘空 ⇒ **整行消失**
 * （含它的行为画像行）——不做「保留标的壳、显示 0 条信号」的中间态（PRD 6.4）。
 *
 * 刻意不就地改传入的 `items`：`diagnosis` 是请求结果，本函数只生产**视图**。
 * `state_since` 等字段随 signal 一起带过去，不需要额外拼。
 */
export function filterDiagnosisItems(
  items: DiagnosisItem[],
  status: StatusFilter
): DiagnosisItem[] {
  if (!items.length) return [];
  if (status === "all") return items;
  const allowed = new Set<string>(ALERT_ACTIONS);
  const out: DiagnosisItem[] = [];
  for (const item of items) {
    const signals = item.signals.filter(s => allowed.has(s.action));
    if (!signals.length) continue;
    out.push({ ...item, signals });
  }
  return out;
}

/** 最多两位小数、去掉尾零 */
export function round(value: number): number {
  return Number(value.toFixed(2));
}

/** 可为 null 的指标：null = 数据不足，显示「—」而不是 0 */
export function formatNullable(
  value: number | null | undefined,
  unit: string
): string {
  return value === null || value === undefined ? "—" : `${round(value)}${unit}`;
}

/**
 * 机会成本（元）：**带符号**。
 * 正 = 提前卖出少赚的；负 = 提前卖出反而躲过下跌——负数必须原样显示。
 */
export function formatSignedMoney(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${value > 0 ? "+" : ""}${round(value)} 元`;
}

/** 收益率差（百分点）：同样带符号，负数=跑输「一直拿着」 */
export function formatSignedPct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${value > 0 ? "+" : ""}${round(value)} 个百分点`;
}

/**
 * 卖出时机拆分的方向词与动态注记（2026-12-10 重设计，设计文档 §3.1）。
 * 「躲过下跌 / 少赚」是**历史事实陈述**（已经发生），不构成建议（合规红线不变）。
 */
export const EARLY_EXIT_LABELS = {
  dodge: "躲过下跌",
  gain: "少赚",
  netPrefix: "净效果",
  basisNote: (day: string): string => `基准日 ${day} 净值`,
  /** 该标的全无已配对卖出（或 split 为 null）时的空态：不显示 ¥0、不下结论 */
  empty: "还没有已配对的卖出记录",
  pairsTotal: (n: number): string => `共 ${n} 笔已配对卖出`
} as const;

/**
 * 恒正金额（元）：≥10 万用「万」一位小数，否则千分位全数；null = 数据不足显「—」。
 * 中文语境「万」比六位数字直观，而 `-435871.36` 这种"长负数"正是误读的放大器——
 * 本函数**只收正数**（拆分两桶恒 ≥ 0），调用方不得把带符号值传进来。
 */
export function formatCnyAmount(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value >= 100000) return `¥${(value / 10000).toFixed(1)} 万`;
  return `¥${Math.round(value).toLocaleString("zh-CN")}`;
}

/** 单侧方向数：`躲过下跌 ¥43.6 万（14 笔）`。count 为 0 / 字段缺失 ⇒ 该侧不渲染（返回 null） */
export function earlyExitSideText(
  label: string,
  amount: number | null | undefined,
  count: number | null | undefined
): string | null {
  if (
    amount === null ||
    amount === undefined ||
    count === null ||
    count === undefined ||
    count === 0
  ) {
    return null;
  }
  return `${label} ${formatCnyAmount(amount)}（${count} 笔）`;
}

/**
 * 净效果（元，带符号入参）：`gain_amount − dodge_amount`。
 * 正 = 整体少赚；负 = 整体少亏；0 = 整体持平。展示文案仍恒正（方向在词里）。
 */
export function earlyExitNetText(
  net: number | null | undefined
): string | null {
  if (net === null || net === undefined) return null;
  if (net === 0) return "整体持平";
  return net > 0
    ? `整体少赚 ${formatCnyAmount(net)}`
    : `整体少亏 ${formatCnyAmount(-net)}`;
}

/**
 * 双桶合并成一行：`躲过下跌 ¥X（n 笔）· 少赚 ¥Y（m 笔）`。
 * 某侧为 0 / 缺失就不渲染该侧；两侧皆空 ⇒ null（调用方显「—」+ 空态注记）。
 * 总览（`early_exit_split`）与逐标的（profile 四字段）共用，口径只此一处。
 */
export function earlyExitSidesText(
  dodgeAmount: number | null | undefined,
  dodgeCount: number | null | undefined,
  gainAmount: number | null | undefined,
  gainCount: number | null | undefined
): string | null {
  const sides = [
    earlyExitSideText(EARLY_EXIT_LABELS.dodge, dodgeAmount, dodgeCount),
    earlyExitSideText(EARLY_EXIT_LABELS.gain, gainAmount, gainCount)
  ].filter((s): s is string => s !== null);
  return sides.length ? sides.join(" · ") : null;
}

/**
 * 「该状态自 X 日起」这句话要不要渲染。
 *
 * 三种情况不渲染（不猜、不编，设计 §12-5）：
 * 1. 没有快照记录（`state_since` 为 null）；
 * 2. 当前诊断是 `watch`——样本不足时快照可能停在一个很旧的日期上，
 *    把它当作「当前状态的起始日」是错的；
 * 3. 日期串不是 `YYYY-MM-DD`。
 */
export function stateSinceText(
  stateSince: string | null | undefined,
  action: SignalAction
): string {
  if (!stateSince) return "";
  if (action === "watch") return "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(stateSince)) return "";
  return STATE_SINCE_TEMPLATE(stateSince);
}
