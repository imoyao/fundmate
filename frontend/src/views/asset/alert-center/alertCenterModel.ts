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
import type {
  WatchlistAlertRule,
  WatchlistAlertType
} from "@/api/watchlistAlerts";

/** 报价快照（`GET /api/watchlist/alerts/overview/` 的 `quote` 字段） */
export interface AlertQuoteSnapshot {
  latest: number | null;
  prev: number | null;
  window_high: number | null;
  as_of: string | null;
}

export type AlertDirection = "up" | "down" | "drawdown" | "pct";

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
  DRAWDOWN: "自高点回撤"
};

export const ALERT_TYPE_ORDER: WatchlistAlertType[] = [
  "PRICE_UP",
  "PRICE_DOWN",
  "CHANGE_PCT",
  "DRAWDOWN"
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

/** 按类型统一入口：`effective` 里没启用的类型不产生距离（界面显示「—」） */
export function distanceOf(
  alertType: WatchlistAlertType,
  threshold: number | null | undefined,
  quote: AlertQuoteSnapshot | null | undefined,
  assetType?: string | null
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
  return drawdownDistance(threshold, quote);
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
  DRAWDOWN: AlertEffective;
}

/** 某标的「有哪些规则在生效」的摘要行（列表页一行看全） */
export interface AlertRuleSummary {
  alertType: WatchlistAlertType;
  threshold: number;
  source: "item" | "family";
  windowDays?: number | null;
}

/**
 * 把「逐标的规则 + 家庭默认」合成摘要行：启用的才进列表。
 *
 * 顺序固定为 涨到 / 跌到 / 单日跌幅 / 回撤（`ALERT_TYPE_ORDER`）——
 * 顺序固定才有「同一张表的同一列」可比性，用户扫一行就知道这只标的盯着哪几条线。
 */
export function summarizeRules(
  rules: WatchlistAlertRule[],
  effective: AlertEffectiveSummary
): AlertRuleSummary[] {
  const out: AlertRuleSummary[] = [];
  for (const alertType of ALERT_TYPE_ORDER) {
    if (alertType === "CHANGE_PCT" || alertType === "DRAWDOWN") {
      const eff = effective[alertType];
      if (!eff?.is_enabled) continue;
      out.push({
        alertType,
        threshold: eff.threshold_value,
        source: eff.source === "item" ? "item" : "family",
        windowDays: eff.window_days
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
      source: "item"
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
  return `${label} ${value}${suffix}`;
}

/**
 * 列表默认**只看已设提醒**的标的（用户 2026-12-19：「只显示已配置预警项」）。
 * 全部自选是一档可切换的视图，不是默认——500 只自选铺开时，真正在盯的那 4 条
 * 会被淹没，用户第一眼看到的是「没有入口」。
 */
export type AlertListFilter = "configured" | "all";

export function isConfiguredRow(row: {
  rules: WatchlistAlertRule[];
  effective: AlertEffectiveSummary;
}): boolean {
  return summarizeRules(row.rules, row.effective).length > 0;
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

/** 「已用 3 / 10 条 · 免费版上限，开通后不限」；付费家庭写「已设 3 条 · 不限条数」。 */
export function quotaText(quota: AlertQuotaLike | null | undefined): string {
  if (!quota) return "";
  if (quota.limit == null) return `已设 ${quota.used} 条 · 不限条数`;
  return `已用 ${quota.used} / ${quota.limit} 条 · 免费版上限，开通后不限`;
}

/** 还能不能新增一条（`limit=null` 不限 ⇒ 恒可）。 */
export function canAddAlert(quota: AlertQuotaLike | null | undefined): boolean {
  if (!quota) return true;
  if (quota.limit == null) return true;
  return quota.used < quota.limit;
}

/** 一条待保存的规则（编辑器 → 页面 → API 的同一形状） */
export interface AlertRuleDraft {
  alertType: WatchlistAlertType;
  threshold: number | null;
  isActive: boolean;
}
