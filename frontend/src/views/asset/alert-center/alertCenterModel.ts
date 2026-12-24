/**
 * 提醒中心纯函数（源 CNB #1684）：阈值文案、**距现价多远**、规则摘要。
 *
 * 为什么单独成文件：这些口径全部可单测、无 DOM 依赖，且「距现价多远」是这次
 * 用户明确点名的体验细节（「用户设置之后，要给出与目前价格的涨跌幅距离」）。
 * 放在页面里会被 `.vue` 的 400 行门禁逼成压缩写法，也测不到。
 *
 * 三条边界（都在函数里明确返回，不靠调用方猜）：
 * - 没有现价（停牌 / 无行情 / 无报价）⇒ 返回 `null`，界面显示「—」，**不拿 0 兜底**；
 * - 阈值与现价重合 ⇒ 「已触及」；已越过 ⇒ 「已越过」并说明是一次性的；
 * - 方向一律**用文字写出来**（涨 / 跌 / 回撤），不靠红绿单独表达（design.md 编码红线）。
 */
import { formatPrice } from "@/utils/pricePrecision";
import { marketBadgeOf } from "@/utils/marketBadge";
import type {
  WatchlistAlertHolding,
  WatchlistAlertRule,
  WatchlistAlertType,
  WatchlistMagnitudeType
} from "@/api/watchlistAlerts";

/** 报价快照（`GET /api/watchlist/alerts/overview/` 的 `quote` 字段） */
export interface AlertQuoteSnapshot {
  latest: number | null;
  prev: number | null;
  window_high: number | null;
  as_of: string | null;
}

export type AlertDirection =
  "up" | "down" | "drawdown" | "pct" | "rise" | "holding";

/** 「距现价多远」的结论（`text` 直接渲染；`reached` 用于徽章语义） */
export interface AlertDistance {
  direction: AlertDirection;
  /** 一句话，含方向词与距离（如「距你设的 8.50 元还需跌 6.85%（约 0.41 元）」） */
  text: string;
  /** 已到 / 已越过这条线 */
  reached: boolean;
}

export const ALERT_TYPE_LABELS: Record<WatchlistAlertType, string> = {
  PRICE_UP: "涨到",
  PRICE_DOWN: "跌到",
  CHANGE_PCT: "单日跌幅",
  CHANGE_UP: "单日涨幅",
  DRAWDOWN: "自高点回撤",
  HOLDING_RETURN_UP: "持有收益率涨到",
  HOLDING_RETURN_DOWN: "持有收益率跌至"
};

/**
 * 该品类能不能设提醒（与后端 `services/alerts/quotes._NO_QUOTE_TYPES` 同口径）。
 *
 * 经理 / 投顾组合 / 指数没有可比行情 ⇒ 扫描永远算不出触发 ⇒ 后端会 422 拒绝。
 * 前端提前判一次，是为了**不把「配了永不响」的选项摆出来**（而不是等 422 再报错）。
 */
export function supportsAlert(assetType?: string | null): boolean {
  const type = (assetType ?? "").trim().toLowerCase();
  return !["manager", "portfolio", "index"].includes(type);
}

export const ALERT_TYPE_ORDER: WatchlistAlertType[] = [
  "PRICE_UP",
  "PRICE_DOWN",
  "CHANGE_PCT",
  "CHANGE_UP",
  "DRAWDOWN",
  "HOLDING_RETURN_UP",
  "HOLDING_RETURN_DOWN"
];

/** 阈值展示：到价按品种精度格式化；幅度类带 % */
export function thresholdText(
  alertType: WatchlistAlertType,
  value: number | null | undefined,
  assetType?: string | null
): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (alertType === "PRICE_UP" || alertType === "PRICE_DOWN") {
    return `${formatPrice(value, assetType)} 元`;
  }
  return `${value}%`;
}

function pctText(value: number): string {
  return `${Math.abs(value).toFixed(2)}%`;
}

/** 场外基金/ETF 的净值是 4 位，价格差也用同一精度（`formatPrice` 单一真源） */
function moneyText(value: number, assetType?: string | null): string {
  return `${formatPrice(value, assetType)} 元`;
}

/**
 * 到价线的距离。
 *
 * - 涨到线：`latest < threshold` ⇒ 还需涨 `(threshold − latest) / latest`；
 * - 跌到线：`latest > threshold` ⇒ 还需跌 `(latest − threshold) / latest`；
 * - 已越过：涨到线 `latest >= threshold`、跌到线 `latest <= threshold`。
 *
 * 现价 ≤ 0 或缺失 ⇒ `null`（不拿 0 兜底：除零会给出 `Infinity%` 这种假数字）。
 */
export function priceDistance(
  alertType: Extract<WatchlistAlertType, "PRICE_UP" | "PRICE_DOWN">,
  threshold: number | null | undefined,
  latest: number | null | undefined,
  assetType?: string | null
): AlertDistance | null {
  if (!Number.isFinite(threshold ?? NaN) || !Number.isFinite(latest ?? NaN)) {
    return null;
  }
  const target = threshold as number;
  const now = latest as number;
  if (now <= 0 || target <= 0) return null;

  const isUp = alertType === "PRICE_UP";
  const reached = isUp ? now >= target : now <= target;
  if (reached) {
    const beyond = (Math.abs(now - target) / now) * 100;
    const word = isUp ? "涨到" : "跌到";
    const over = now === target ? "已触及" : `已越过 ${pctText(beyond)}`;
    return {
      direction: isUp ? "up" : "down",
      text: `${over}你设的${word}线 ${moneyText(target, assetType)}（一次性提醒）`,
      reached: true
    };
  }

  const gapPct = (Math.abs(target - now) / now) * 100;
  const gapMoney = Math.abs(target - now);
  const verb = isUp ? "涨" : "跌";
  return {
    direction: isUp ? "up" : "down",
    text: `距你设的 ${moneyText(target, assetType)} 还需${verb} ${pctText(gapPct)}（约 ${moneyText(gapMoney, assetType)}）`,
    reached: false
  };
}

/**
 * 单日跌幅线的距离：拿当日涨跌幅（`latest` vs `prev`）与阈值比。
 *
 * 只报下跌方向（与后端 `pct_triggered` 同口径）：当日上涨时距离写成
 * 「今日涨 X%，距 -N% 还差 M 个百分点」——不把上涨说成「接近触发」。
 * `prev` 缺失 ⇒ `null`（算不出当日涨跌幅）。
 */
export function pctDistance(
  threshold: number | null | undefined,
  quote: AlertQuoteSnapshot | null | undefined
): AlertDistance | null {
  if (!Number.isFinite(threshold ?? NaN)) return null;
  const latest = quote?.latest ?? null;
  const prev = quote?.prev ?? null;
  if (latest == null || prev == null || prev <= 0) return null;

  const today = ((latest - prev) / prev) * 100;
  const line = -Math.abs(threshold as number);
  if (today <= line) {
    return {
      direction: "pct",
      text: `今日 ${pctText(today)} 已越过你设的 -${Math.abs(threshold as number)}% 线`,
      reached: true
    };
  }
  const gap = Math.abs(line - today);
  const side =
    today >= 0 ? `今日涨 ${pctText(today)}` : `今日跌 ${pctText(today)}`;
  return {
    direction: "pct",
    text: `${side}，距你设的 -${Math.abs(threshold as number)}% 还差 ${gap.toFixed(2)} 个百分点`,
    reached: false
  };
}

/**
 * 自高点回撤线的距离：当前回撤 = `(window_high − latest) / window_high`。
 *
 * `window_high` 缺失 / 非正 ⇒ `null`。已越过阈值写「已越过」：回撤是持续状态，
 * 同一周只提醒一次（与后端 `weekly_anchor` 同口径），所以文案里点出这一点。
 */
export function drawdownDistance(
  threshold: number | null | undefined,
  quote: AlertQuoteSnapshot | null | undefined
): AlertDistance | null {
  if (!Number.isFinite(threshold ?? NaN)) return null;
  const latest = quote?.latest ?? null;
  const high = quote?.window_high ?? null;
  if (latest == null || high == null || high <= 0) return null;

  const current = ((high - latest) / high) * 100;
  const line = Math.abs(threshold as number);
  if (current >= line) {
    return {
      direction: "drawdown",
      text: `当前回撤 ${pctText(current)}，已越过你设的 ${line}%（同一周只提醒一次）`,
      reached: true
    };
  }
  return {
    direction: "drawdown",
    text: `当前回撤 ${pctText(current)}，距你设的 ${line}% 还差 ${(line - current).toFixed(2)} 个百分点`,
    reached: false
  };
}

/**
 * 单日涨幅线的距离：拿当日涨跌幅与阈值比（只报上涨方向，与后端 `pct_up_triggered` 同口径）。
 * `prev` 缺失 ⇒ `null`。
 */
export function riseDistance(
  threshold: number | null | undefined,
  quote: AlertQuoteSnapshot | null | undefined
): AlertDistance | null {
  if (!Number.isFinite(threshold ?? NaN)) return null;
  const latest = quote?.latest ?? null;
  const prev = quote?.prev ?? null;
  if (latest == null || prev == null || prev <= 0) return null;

  const today = ((latest - prev) / prev) * 100;
  const line = Math.abs(threshold as number);
  if (today >= line) {
    return {
      direction: "rise",
      text: `今日涨 ${pctText(today)} 已越过你设的 +${line}% 线`,
      reached: true
    };
  }
  const gap = line - today;
  const side =
    today >= 0 ? `今日涨 ${pctText(today)}` : `今日跌 ${pctText(today)}`;
  return {
    direction: "rise",
    text: `${side}，距你设的 +${line}% 还差 ${gap.toFixed(2)} 个百分点`,
    reached: false
  };
}

function signedPctText(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/**
 * 持有收益率提醒线的距离：按最新价与持仓加权成本算出的持有收益率与阈值比。
 * 无持仓 / 缺收益率 ⇒ `null`（不拿 0 兜底）。
 */
export function holdingReturnDistance(
  alertType: Extract<
    WatchlistAlertType,
    "HOLDING_RETURN_UP" | "HOLDING_RETURN_DOWN"
  >,
  threshold: number | null | undefined,
  holding: WatchlistAlertHolding | null | undefined
): AlertDistance | null {
  if (!Number.isFinite(threshold ?? NaN)) return null;
  if (!holding?.has_holding || holding.return_pct == null) return null;
  const ret = holding.return_pct;
  const line = Math.abs(threshold as number);
  const isUp = alertType === "HOLDING_RETURN_UP";
  const target = isUp ? line : -line;
  const reached = isUp ? ret >= target : ret <= target;
  if (reached) {
    return {
      direction: "holding",
      text: `当前持有收益率 ${signedPctText(ret)}，已越过你设的 ${signedPctText(target)}`,
      reached: true
    };
  }
  const gap = isUp ? target - ret : ret - target;
  return {
    direction: "holding",
    text: `当前持有收益率 ${signedPctText(ret)}，距你设的 ${signedPctText(target)} 还差 ${gap.toFixed(2)} 个百分点`,
    reached: false
  };
}

/** 按类型统一入口：`effective` 里没启用的类型不产生距离（界面显示「—」） */
export function distanceOf(
  alertType: WatchlistAlertType,
  threshold: number | null | undefined,
  quote: AlertQuoteSnapshot | null | undefined,
  assetType?: string | null,
  holding?: WatchlistAlertHolding | null
): AlertDistance | null {
  if (alertType === "PRICE_UP" || alertType === "PRICE_DOWN") {
    return priceDistance(
      alertType,
      threshold,
      quote?.latest ?? null,
      assetType
    );
  }
  if (alertType === "CHANGE_PCT") return pctDistance(threshold, quote);
  if (alertType === "CHANGE_UP") return riseDistance(threshold, quote);
  if (alertType === "DRAWDOWN") return drawdownDistance(threshold, quote);
  return holdingReturnDistance(alertType, threshold, holding);
}

/** 生效口径（后端 `effective[type]`）：`source` 区分「沿用默认」与「自己设的」 */
export interface AlertEffective {
  is_enabled: boolean;
  threshold_value: number;
  window_days: number | null;
  source: "item" | "family" | "off";
}

export interface AlertEffectiveSummary {
  CHANGE_PCT: AlertEffective;
  CHANGE_UP?: AlertEffective;
  DRAWDOWN: AlertEffective;
}

/** 某标的「有哪些规则在生效」的摘要行（列表页一行看全） */
export interface AlertRuleSummary {
  alertType: WatchlistAlertType;
  threshold: number;
  source: "item" | "family";
  windowDays?: number | null;
  stepPct?: number | null;
  lastTriggeredAt?: string | null;
}

const FAMILY_TYPES: WatchlistMagnitudeType[] = [
  "CHANGE_PCT",
  "CHANGE_UP",
  "DRAWDOWN"
];

/**
 * 把「逐标的规则 + 家庭默认」合成摘要行：启用的才进列表。
 *
 * 顺序固定为 涨到 / 跌到 / 单日跌幅 / 单日涨幅 / 回撤 / 持有收益率（`ALERT_TYPE_ORDER`）——
 * 顺序固定才有「同一张表的同一列」可比性，用户扫一行就知道这只标的盯着哪几条线。
 */
export function summarizeRules(
  rules: WatchlistAlertRule[],
  effective: AlertEffectiveSummary
): AlertRuleSummary[] {
  const out: AlertRuleSummary[] = [];
  for (const alertType of ALERT_TYPE_ORDER) {
    if (FAMILY_TYPES.includes(alertType as WatchlistMagnitudeType)) {
      const eff = effective[alertType as WatchlistMagnitudeType];
      if (!eff?.is_enabled) continue;
      const rule = rules.find(
        r => r.alert_type === alertType && r.is_active !== false
      );
      out.push({
        alertType,
        threshold: eff.threshold_value,
        source: eff.source === "item" ? "item" : "family",
        windowDays: eff.window_days,
        stepPct: rule?.step_pct ?? null,
        lastTriggeredAt: rule?.last_triggered_at ?? null
      });
      continue;
    }
    const rule = rules.find(
      r => r.alert_type === alertType && r.is_active !== false
    );
    if (!rule) continue;
    out.push({
      alertType,
      threshold: rule.threshold_value,
      source: "item",
      stepPct: rule.step_pct ?? null,
      lastTriggeredAt: rule.last_triggered_at ?? null
    });
  }
  return out;
}

/** 是否有任何规则生效（列表页「未设提醒」的空态判据） */
export function hasAnyRule(
  rules: WatchlistAlertRule[],
  effective: AlertEffectiveSummary
): boolean {
  return summarizeRules(rules, effective).length > 0;
}

/** 规则来源标签：让用户一眼看出「这条线是我设的还是默认带来的」 */
export function sourceLabel(source: "item" | "family" | "off"): string {
  if (source === "item") return "自设";
  if (source === "family") return "沿用默认";
  return "未启用";
}

/** 摘要行的一句话（列表页 chip 文案，如「涨到 1,500.00 元」「单日跌幅 5%（沿用默认）」） */
export function ruleChipText(
  rule: AlertRuleSummary,
  assetType?: string | null
): string {
  const label = ALERT_TYPE_LABELS[rule.alertType];
  const value = thresholdText(rule.alertType, rule.threshold, assetType);
  const suffix = rule.source === "family" ? "（沿用默认）" : "";
  if (rule.alertType === "DRAWDOWN") {
    return `${label} ${value}（近 ${rule.windowDays ?? 60} 日）${suffix}`;
  }
  if (
    (rule.alertType === "HOLDING_RETURN_UP" ||
      rule.alertType === "HOLDING_RETURN_DOWN") &&
    rule.stepPct
  ) {
    const verb = rule.alertType === "HOLDING_RETURN_UP" ? "涨" : "跌";
    return `${label} ${value}（每再${verb} ${rule.stepPct}% 再提醒）${suffix}`;
  }
  return `${label} ${value}${suffix}`;
}

/** 规则运行态：生效中 / 已触发（一次性到价触发后停用）/ 已停用 */
export type AlertRuleStatus = "active" | "triggered" | "disabled";

export function ruleStatusOf(rule: WatchlistAlertRule): AlertRuleStatus {
  if (rule.is_active !== false) return "active";
  return rule.last_triggered_at ? "triggered" : "disabled";
}

export function formatTriggeredAt(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function ruleStatusText(rule: WatchlistAlertRule): string {
  const status = ruleStatusOf(rule);
  if (status === "active") return "生效中";
  if (status === "triggered") {
    return `已触发 · ${formatTriggeredAt(rule.last_triggered_at)}`;
  }
  return "已停用";
}

export interface InactiveRuleSummary {
  id: number;
  alertType: WatchlistAlertType;
  text: string;
}

/** 停用 / 已触发规则摘要（不随生效摘要消失，列表里要看得见） */
export function inactiveRuleSummary(
  rules: WatchlistAlertRule[],
  assetType?: string | null
): InactiveRuleSummary[] {
  return rules
    .filter(r => r.is_active === false)
    .map(r => {
      const label = ALERT_TYPE_LABELS[r.alert_type];
      const value = thresholdText(r.alert_type, r.threshold_value, assetType);
      return {
        id: r.id,
        alertType: r.alert_type,
        text: `${label} ${value} · ${ruleStatusText(r)}`
      };
    });
}

/**
 * 列表默认**只看已设提醒**的标的（用户 2026-12-19：「只显示已配置预警项」）。
 * 全部自选是一档可切换的视图，不是默认——500 只自选铺开时，真正在盯的那 4 条
 * 会被淹没，用户第一眼看到的是「没有入口」。
 */
export type AlertListFilter = "configured" | "all";

/**
 * 「已单独设过提醒」= **这条标的自己有规则行**（`rules.length > 0`）。
 *
 * 判据里**不含** `summarizeRules(...)`：后者会把「沿用家庭默认」的幅度类也算成生效，
 * 于是只要开了家庭默认，500 多只自选全都被判成已设（页头「536 只已单独设过」、
 * 「已设提醒」筛选器失效、添加预警的候选恒空）。沿用默认的另由 `inheritsFamilyDefault`
 * 表达——「我盯着它」和「默认口径顺带覆盖到它」是两件事。
 */
export function isConfiguredRow(row: { rules: WatchlistAlertRule[] }): boolean {
  // 停用 / 已触发规则也算「已设提醒」——到价触发后自动停用，不能从列表里消失
  return row.rules.length > 0;
}

/** 没有任何自有规则，但有「沿用家庭默认」的规则在生效（与「已设」互斥） */
export function inheritsFamilyDefault(row: {
  rules: WatchlistAlertRule[];
  effective: AlertEffectiveSummary;
}): boolean {
  if (isConfiguredRow(row)) return false;
  return summarizeRules(row.rules, row.effective).some(
    r => r.source === "family"
  );
}

export function filterAlertRows<
  T extends { rules: WatchlistAlertRule[]; effective: AlertEffectiveSummary }
>(rows: T[], filter: AlertListFilter): T[] {
  return filter === "configured" ? rows.filter(isConfiguredRow) : rows;
}

/** 配额（源 CNB #1684）：免费 10 条、付费不限。`limit=null` 即不限。 */
export interface AlertQuotaLike {
  used: number;
  limit: number | null;
  remaining: number | null;
  is_paid: boolean;
}

/* 三轮：`quotaText` / `canAddAlert` 已由 `quotaView` / `quotaBlocksAdd` 取代
   （原先只有一句「已用 3 / 10 · 开通后不限」，看不出「快满了」还是「满了」）。
   保留同名函数会让两套口径并存，故一并删除。 */

/** 一条待保存的规则（编辑器 → 页面 → API 的同一形状） */
export interface AlertRuleDraft {
  alertType: WatchlistAlertType;
  threshold: number | null;
  isActive: boolean;
  /** 持有收益率类的再次提醒步进（百分点）；其余类型不传 */
  stepPct?: number | null;
}

/**
 * 标的身份展示（源 CNB #1684 三轮：ui-ux 系统性意见第 1 条）。
 *
 * 反查链修的是「编码当名字」，但**前端仍可能是 `name === symbol`**（反查未命中时
 * 后端 `display_name` 兜底回 symbol）⇒ 页面把同一个 `SZ000008` 渲染两遍。
 * 这里把「名称是否可信」变成纯函数判据：不可信就写占位「代码待补名称」，
 * 编码只在副信息位置出现**一次**（ui-ux「Compact Label Overflow：不要把值重复」）。
 */
export interface AlertItemIdentity {
  symbol: string;
  name?: string | null;
  asset_type?: string | null;
  venue?: string | null;
}

export interface AlertNameDisplay {
  /** 主行名称；反查失败时是占位「代码待补名称」，**绝不返回 symbol 本身** */
  name: string;
  /** 主行名称是否为兜底占位（界面可据此用次要色） */
  fallback: boolean;
  /** 编码（只渲染一次的位置） */
  code: string;
  /** 市场徽标（交易所级：沪 / 深 / 北 / 港 / 美 + 场外 + 指数），无则空串 */
  badge: string;
}

/** 场内 symbol 的裸码（`SZ000008` → `000008`），用于判定「名称是不是编码的另一种写法」 */
function bareCodeOf(symbol: string): string {
  const s = (symbol || "").trim().toUpperCase();
  if (s.startsWith("SH") || s.startsWith("SZ") || s.startsWith("BJ")) {
    return s.slice(2);
  }
  return s;
}

/* 四轮（源 CNB #1684）：徽标口径收口到全站唯一实现 `@/utils/marketBadge`。
   此前这里是**第二份**实现，且已漂移出两处不一致：
   - 它按代码段推「科创 / 创业板」（board 级）——四轮 owner 拍板只做到
     **交易所级**（沪 / 深 / 北 / 港 / 美），板块级会重新打开「不许靠代码形态猜
     市场」的口子（见 `backend/app/core/venues.py`）；
   - 它给 `asset_type=bond` 硬写「可转债」——那其实是**类型**（`typeLabel` 已在
     渲染），不是市场徽标。
   现在直接转调唯一实现，两份实现不会再漂。 */
export { marketBadgeOf };

/** 名称 + 编码 + 徽标的展示组合：名称不可信就兜底，编码只出现一次 */
export function identityOf(item: AlertItemIdentity): AlertNameDisplay {
  const symbol = (item.symbol || "").trim();
  const bare = bareCodeOf(symbol);
  const raw = (item.name || "").trim();
  const upper = raw.toUpperCase();
  const duplicated =
    upper === symbol.toUpperCase() || (bare !== "" && upper === bare);
  const fallback = raw === "" || duplicated;
  return {
    name: fallback ? "代码待补名称" : raw,
    fallback,
    code: symbol,
    badge: marketBadgeOf(item)
  };
}

/**
 * 额度的**分层反馈**（ui-ux 系统性意见第 4 条）：只给一行小字时，
 * 「9/10」与「10/10」读起来都是同一句灰字。这里把「用量 → 档位 → 文案」算成纯函数，
 * 界面按 `level` 决定进度条颜色与是否常驻解释。
 *
 * 三档文案口径：
 * - `ok`：`已用 4 / 10`；
 * - `near`（还能加 2 条以内）：附加「再设 N 条将达上限」（渐进提示，不是拦截）；
 * - `full`：附加「已达免费上限，开通后不限」——**满额不要只把按钮灰掉**，
 *   原因必须写在看得见的地方（ui-ux「Disabled States：别用 disabled 隐藏缺什么」）。
 *
 * 边界：`limit === null`（付费/不限）走 `unlimited`，不画进度条——没有分母的
 * 进度条只会让人以为有上限。`quota` 缺失（接口还没回来）走 `unknown`，不显示任何额度文案。
 */
export type AlertQuotaLevel = "unknown" | "unlimited" | "ok" | "near" | "full";

/** 「要接近上限了」的剩余条数阈值：再设 2 条以内就提示 */
export const ALERT_QUOTA_NEAR_REMAINING = 2;

export interface AlertQuotaView {
  level: AlertQuotaLevel;
  used: number;
  limit: number | null;
  /** 0–100（无上限 / 未知时为 0） */
  percent: number;
  /** 主文案（进度条旁的数字与标签） */
  text: string;
  /** 附加说明（近上限 / 满额时非空；其余为空串） */
  hint: string;
  /** 还能新增几条（不限 / 未知时为 null） */
  remaining: number | null;
}

export function quotaView(
  quota: AlertQuotaLike | null | undefined
): AlertQuotaView {
  if (!quota) {
    return {
      level: "unknown",
      used: 0,
      limit: null,
      percent: 0,
      text: "",
      hint: "",
      remaining: null
    };
  }
  if (quota.limit == null) {
    return {
      level: "unlimited",
      used: quota.used,
      limit: null,
      percent: 0,
      text: `已设 ${quota.used} 条 · 不限条数`,
      hint: "",
      remaining: null
    };
  }
  const limit = quota.limit;
  const used = Math.max(0, quota.used);
  const remaining = Math.max(0, limit - used);
  const percent =
    limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const base = `已用 ${used} / ${limit}`;
  if (remaining === 0) {
    return {
      level: "full",
      used,
      limit,
      percent: 100,
      text: `${base} · 已达上限`,
      hint: "已达免费上限，开通后不限",
      remaining
    };
  }
  if (remaining <= ALERT_QUOTA_NEAR_REMAINING) {
    return {
      level: "near",
      used,
      limit,
      percent,
      text: base,
      hint: `再设 ${remaining} 条将达上限`,
      remaining
    };
  }
  return { level: "ok", used, limit, percent, text: base, hint: "", remaining };
}

/** 还能不能再添加：按 `quotaView.level` 判定（`full` 即不能） */
export function quotaBlocksAdd(
  quota: AlertQuotaLike | null | undefined
): boolean {
  return quotaView(quota).level === "full";
}

/** 本次最多还能勾选几只（弹窗多选按剩余额度限制；不限/未知返回 null 表示不设限） */
export function selectableLimit(
  quota: AlertQuotaLike | null | undefined
): number | null {
  const view = quotaView(quota);
  return view.remaining;
}

/* ── 预设模板（2026-12-19）：股票类 / 混合类 / 债券类，一键套用到多只标的 ── */

export type AlertPresetCategory = "stock" | "mixed" | "bond";

export interface AlertPresetRule {
  alertType: WatchlistMagnitudeType;
  threshold: number;
}

export interface AlertPresetTemplate {
  category: AlertPresetCategory;
  label: string;
  description: string;
  rules: AlertPresetRule[];
}

export const ALERT_PRESET_ORDER: AlertPresetCategory[] = [
  "stock",
  "mixed",
  "bond"
];

/**
 * 三类模板的默认阈值（用户参考：债券日常零点几个点、1 个点算大跌；
 * 股票 3–5 个点关注、20 个点回撤也常见）。套用后仍可逐只修改个别值。
 */
export const ALERT_PRESET_TEMPLATES: Record<
  AlertPresetCategory,
  AlertPresetTemplate
> = {
  stock: {
    category: "stock",
    label: "股票类",
    description: "波动较大，阈值相对宽松",
    rules: [
      { alertType: "CHANGE_PCT", threshold: 5 },
      { alertType: "CHANGE_UP", threshold: 5 },
      { alertType: "DRAWDOWN", threshold: 20 }
    ]
  },
  mixed: {
    category: "mixed",
    label: "混合类",
    description: "股债混合，阈值居中",
    rules: [
      { alertType: "CHANGE_PCT", threshold: 3 },
      { alertType: "CHANGE_UP", threshold: 3 },
      { alertType: "DRAWDOWN", threshold: 12 }
    ]
  },
  bond: {
    category: "bond",
    label: "债券类",
    description: "波动较小，1 个点即视为大跌",
    rules: [
      { alertType: "CHANGE_PCT", threshold: 1 },
      { alertType: "CHANGE_UP", threshold: 1 },
      { alertType: "DRAWDOWN", threshold: 5 }
    ]
  }
};

export function presetTemplateOf(
  category: AlertPresetCategory
): AlertPresetTemplate {
  return ALERT_PRESET_TEMPLATES[category] ?? ALERT_PRESET_TEMPLATES.mixed;
}

export function presetCategoryLabel(
  category: AlertPresetCategory | null | undefined
): string {
  if (!category) return "混合类";
  return presetTemplateOf(category).label;
}

/** 某只标的推断的模板分类：优先后端下发的 `preset_category`，缺省按资产类型兜底 */
export function resolvePresetCategory(row: {
  item: {
    asset_type?: string | null;
    preset_category?: AlertPresetCategory | null;
  };
}): AlertPresetCategory {
  if (row.item.preset_category) return row.item.preset_category;
  const at = (row.item.asset_type ?? "").toLowerCase();
  if (at === "bond") return "bond";
  if (at === "stock" || at === "etf" || at === "index") return "stock";
  return "mixed";
}

/** 模板一句话摘要（弹窗里展示会写入哪些阈值） */
export function presetRuleSummary(template: AlertPresetTemplate): string {
  return template.rules
    .map(rule => `${ALERT_TYPE_LABELS[rule.alertType]} ${rule.threshold}%`)
    .join(" · ");
}

/** 模板阈值可调后的提交前校验：每条都必须是正数（清空输入会落成 0） */
export function presetRulesValid(rules: AlertPresetRule[]): boolean {
  return (
    rules.length > 0 &&
    rules.every(rule => Number.isFinite(rule.threshold) && rule.threshold > 0)
  );
}

/** 是否属于家庭默认可配置的幅度类（这三类删除后可能回落到家庭默认） */
export function isFamilyAlertType(alertType: WatchlistAlertType): boolean {
  return FAMILY_TYPES.includes(alertType as WatchlistMagnitudeType);
}

/**
 * 启停切换按钮文案：生效中显示「停用」，已停用 / 已触发显示「启用」。
 * 此前只能删不能停，用户想临时关掉一条线只能删掉重建（阈值与触发记录一起丢）。
 */
export function ruleToggleActionText(isActive: boolean): string {
  return isActive ? "停用" : "启用";
}

/** 单条删除确认的标题：带上类型，避免在抽屉 / 列表上分不清删的是哪一条 */
export function ruleDeleteConfirmTitle(alertType: WatchlistAlertType): string {
  return `删除「${ALERT_TYPE_LABELS[alertType]}」提醒`;
}

export interface RuleDeleteExplain {
  /** 本条规则的阈值（到价 / 持有收益率写进文案，用户确认的是「哪一条线」） */
  threshold?: number | null;
  /** 品种类型（决定到价的小数位） */
  assetType?: string | null;
  /** 幅度类：家庭默认当前是否开着（开着 ⇒ 删完仍会按默认阈值提醒） */
  familyEnabled?: boolean;
  /** 幅度类：家庭默认的阈值 */
  familyThreshold?: number | null;
}

/**
 * 单条删除的确认正文：把「删完会发生什么」说清，而不是只问「确认删除？」。
 *
 * 幅度类有两种完全不同的后果，而它们长得一模一样：
 * - 家庭默认开着 ⇒ 删掉的只是这只标的的**覆盖行**，之后仍会按默认阈值提醒；
 * - 家庭默认关着 ⇒ 这是唯一来源，删掉就真的不再提醒。
 * 到价 / 持有收益率没有家庭默认，删掉即不再提醒该条线。
 */
export function ruleDeleteConfirmMessage(
  alertType: WatchlistAlertType,
  options: RuleDeleteExplain = {}
): string {
  const {
    threshold,
    assetType,
    familyEnabled = false,
    familyThreshold
  } = options;
  if (isFamilyAlertType(alertType)) {
    if (familyEnabled) {
      const fallback =
        Number.isFinite(familyThreshold ?? NaN) && familyThreshold != null
          ? `（${thresholdText(alertType, familyThreshold, assetType)}）`
          : "";
      return `删除后这只标的将沿用家庭默认${fallback}仍会提醒。`;
    }
    const line = thresholdText(alertType, threshold, assetType);
    return `删除后不再提醒：${ALERT_TYPE_LABELS[alertType]} ${line}（家庭默认未开启）。`;
  }
  const line = thresholdText(alertType, threshold, assetType);
  return `删除后不再提醒：${ALERT_TYPE_LABELS[alertType]} ${line}。`;
}

/** 卡片级「全部删除」的确认正文：必须带条数，用户才知道一次删掉了几条 */
export function ruleBatchDeleteConfirmMessage(count: number): string {
  return `已为本产品设置 ${count} 条提醒，确认全部删除？`;
}

/**
 * 套用模板会**新增**几条规则（覆盖既有规则不消耗配额）。
 * 弹窗据此提示剩余额度够不够，避免提交到一半被 429 截断。
 *
 * `keys` 是 `row.item.key`（#3854：行身份不再保证有数字 id）。
 */
export function presetNewRuleCount(
  rows: Array<{ item: { key: string }; rules: WatchlistAlertRule[] }>,
  keys: string[],
  template: AlertPresetTemplate
): number {
  const byKey = new Map(rows.map(row => [row.item.key, row]));
  let count = 0;
  for (const key of keys) {
    const row = byKey.get(key);
    if (!row) continue;
    for (const rule of template.rules) {
      if (!row.rules.some(r => r.alert_type === rule.alertType)) count += 1;
    }
  }
  return count;
}

/**
 * 某只标的套用模板时**会被跳过**的规则（源 CNB #1877）。
 *
 * 用户那句「自定义的规则不该被模板覆盖」成立：`upsertAlert` 是覆盖式写入，
 * 会把用户自己设的阈值改掉、还清 `last_triggered_at`。故套用模板改为**只补空缺**：
 * 该标的该类型已有规则（含停用 / 已触发）就跳过。这里算出会被跳过的条数，
 * 弹窗据此提前告知（「将跳过 N 条你自己设过的规则」）。
 */
export function presetSkippedRuleCount(
  rows: Array<{ item: { key: string }; rules: WatchlistAlertRule[] }>,
  keys: string[],
  template: AlertPresetTemplate
): number {
  const byKey = new Map(rows.map(row => [row.item.key, row]));
  let count = 0;
  for (const key of keys) {
    const row = byKey.get(key);
    if (!row) continue;
    for (const rule of template.rules) {
      if (row.rules.some(r => r.alert_type === rule.alertType)) count += 1;
    }
  }
  return count;
}

/** 模板按分类预选的标的 key（默认勾上同类，用户可再增减） */
export function presetPreselectedIds(
  rows: Array<{
    item: {
      key: string;
      asset_type?: string | null;
      preset_category?: AlertPresetCategory | null;
    };
  }>,
  category: AlertPresetCategory
): string[] {
  return rows
    .filter(row => resolvePresetCategory(row) === category)
    .map(row => row.item.key);
}
