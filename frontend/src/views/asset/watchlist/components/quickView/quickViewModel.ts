import type { WatchlistItem } from "@/api/watchlist";
import type {
  AlertBatchOperation,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import type { AdvisorAdjustItem } from "@/api/funds";
import { advisorOpTone, advisorRatioText } from "@/utils/advisorAdjust";

/** 非交易实体（组合 / 经理）：不展示代码、不展示「持有」区 */
export const COMPOSITE_TYPES = new Set(["manager", "portfolio"]);
/** 不可持有品类：与 columnDefs.TRADABLE_TYPES 互补 */
export const NON_HOLDABLE_TYPES = new Set(["index", "manager", "portfolio"]);

export function normalizeAssetType(t?: string | null): string {
  return (t || "").toLowerCase();
}

export function isCompositeType(t?: string | null): boolean {
  return COMPOSITE_TYPES.has(normalizeAssetType(t));
}

export function isHoldableType(t?: string | null): boolean {
  return !NON_HOLDABLE_TYPES.has(normalizeAssetType(t));
}

/** 投顾组合：额外展示策展元数据与策略简介（#1468） */
export function isPortfolioType(t?: string | null): boolean {
  return normalizeAssetType(t) === "portfolio";
}

/** 且慢平台：官方接口只覆盖 `alfa/portfolio`，计划型组合仍靠快照推导，空态要额外说明（不是故障） */
export function isQiemanPlatform(platform?: string | null): boolean {
  return (platform || "").toUpperCase() === "QIEMAN";
}

/** 组合净值 + 净值日期，合并成「1.2345（截至 2026-09-11）」 */
export function navTextOf(
  nav: number | null | undefined,
  date?: string | null
): string {
  if (nav == null) return "";
  const d = date;
  return d ? `${nav.toFixed(4)}（截至 ${d}）` : nav.toFixed(4);
}

/** 只放行 http(s)：外部站点 url 直接插 href 有注入风险 */
export function safeHttpUrl(raw?: string | null): string {
  if (!raw) return "";
  try {
    const u = new URL(raw);
    return u.protocol === "http:" || u.protocol === "https:" ? raw : "";
  } catch {
    return "";
  }
}

/**
 * 组合类标的的分层信息，逐项返回（平台 / 主理人 / 策略；经理为所属公司）。
 *
 * 为什么给数组而不是拼好的串：抽屉识别信息行由外壳 `ProductDrawer` 的 `meta` 渲染，
 * 它要按「实际有值的项」插 `·` 分隔符与代码、品类胶囊一起排；先拼成串再拆是退化解。
 */
export function compositeMetaParts(
  item: WatchlistItem | null,
  assetType?: string | null
): string[] {
  if (!item) return [];
  if (isPortfolioType(assetType)) {
    return [
      item.advisor_platform,
      item.advisor_host,
      item.advisor_strategy_type
    ].filter((v): v is string => !!v);
  }
  if (normalizeAssetType(assetType) === "manager") {
    return item.manager_company ? [item.manager_company] : [];
  }
  return [];
}

/** 组合类标的的分层信息（平台 · 主理人 · 策略；经理为所属公司） */
export function compositeMetaOf(
  item: WatchlistItem | null,
  assetType?: string | null
): string {
  return compositeMetaParts(item, assetType).join(" · ");
}

export function groupTextOf(names?: string[] | null): string {
  const list = names ?? [];
  return list.length ? list.join("、") : "—";
}

/**
 * 分组名，**没有就返回空串**。
 *
 * 与 `groupTextOf` 的差别只在空值语义：抽屉备注区末行的元信息是「有才写」的一条，
 * 缺项整段跳过；而键值行必须有一个占位符（`—`），否则读者不知道这行是空的。
 */
export function groupNamesText(names?: string[] | null): string {
  return (names ?? []).filter(Boolean).join("、");
}

/** tag_ids → 名称；查不到的 id 直接丢掉（标签被删时不应显示空白项） */
export function tagTextOf(
  ids: number[] | null | undefined,
  allTags?: { id: number; name: string; color?: string | null }[] | null
): string {
  const names = (ids ?? [])
    .map(id => allTags?.find(t => t.id === id)?.name)
    .filter((n): n is string => !!n);
  return names.length ? names.join("、") : "—";
}

/** 标签名，**没有就返回空串**（同上，供备注区元信息用） */
export function tagNamesText(
  ids: number[] | null | undefined,
  allTags?: { id: number; name: string; color?: string | null }[] | null
): string {
  const names = (ids ?? [])
    .map(id => allTags?.find(t => t.id === id)?.name)
    .filter((n): n is string => !!n);
  return names.join("、");
}

/**
 * 加仓/减仓用涨跌语义色，新增/持平/建仓用中性色（不是「行情」，别误导）。
 * 方向判定与比例文案收口在 `@/utils/advisorAdjust`（#2740：详情页持仓区块也要用同一口径），
 * 这里只负责映射成本抽屉自己的类名。
 */
export function opClassOf(op: string | null): string {
  const tone = advisorOpTone(op);
  if (tone === "add") return "wqv-op wqv-op--add";
  if (tone === "cut") return "wqv-op wqv-op--cut";
  return "wqv-op";
}

/** 调仓比例：只有一侧有值时也要说清是哪一侧（「→ —」而不是空） */
export function ratioTextOf(it: AdvisorAdjustItem): string {
  return advisorRatioText(it);
}

/** 有行情价才算「最新价」（0 是脏值，与缺失同处理） */
export function hasPriceOf(item: WatchlistItem | null): boolean {
  return item?.current_price != null && item.current_price !== 0;
}

export function hasChangeOf(item: WatchlistItem | null): boolean {
  return item?.change_pct != null;
}

/** http 拦截器可能已拆信封也可能没拆（仓库里两种写法并存），这里都兜住 */
export function unwrap<T>(res: unknown): T | null {
  if (!res) return null;
  const r = res as { data?: unknown };
  return ((r.data ?? res) as T) ?? null;
}

/* ------------------------- 速览抽屉「提醒」区纯逻辑 ------------------------- */

/** 抽屉提醒表单草稿（四类规则：到价×2 与幅度×2） */
export interface QuickAlertDraft {
  priceUp: { enabled: boolean; value: number };
  priceDown: { enabled: boolean; value: number };
  pct: { enabled: boolean; value: number };
  drawdown: { enabled: boolean; value: number };
}

/** 只取一份值快照：脏判定靠它做基线，不把响应式代理塞进比较 */
export function snapshotAlertDraft(draft: QuickAlertDraft): QuickAlertDraft {
  return {
    priceUp: { enabled: draft.priceUp.enabled, value: draft.priceUp.value },
    priceDown: {
      enabled: draft.priceDown.enabled,
      value: draft.priceDown.value
    },
    pct: { enabled: draft.pct.enabled, value: draft.pct.value },
    drawdown: {
      enabled: draft.drawdown.enabled,
      value: draft.drawdown.value
    }
  };
}

/** 表单相对基线是否被改过（改回原值应重新变干净：没改就不该能点保存） */
export function isAlertDraftDirty(
  draft: QuickAlertDraft,
  baseline: QuickAlertDraft | null
): boolean {
  if (!baseline) return false;
  return (
    draft.priceUp.enabled !== baseline.priceUp.enabled ||
    draft.priceUp.value !== baseline.priceUp.value ||
    draft.priceDown.enabled !== baseline.priceDown.enabled ||
    draft.priceDown.value !== baseline.priceDown.value ||
    draft.pct.enabled !== baseline.pct.enabled ||
    draft.pct.value !== baseline.pct.value ||
    draft.drawdown.enabled !== baseline.drawdown.enabled ||
    draft.drawdown.value !== baseline.drawdown.value
  );
}

/**
 * 把「表单草稿 + 详情」翻译成一次批量请求的 ops 列表。
 *
 * 分流口径逐条对齐此前的逐条保存实现（只把执行方式换成批量）：
 * - 到价（PRICE_UP / PRICE_DOWN）：启用 → upsert active；停用且既有规则仍 active → patch 停用；
 * - 幅度（CHANGE_PCT / DRAWDOWN）：启用 → upsert active；停用且既有规则 → 仅当仍 active 才 patch；
 *   无既有规则且家庭默认开着 → upsert 一条停用规则，否则会被家庭默认重新点亮；
 * - patch 只传 is_active：后端 update_alert 本来就不改阈值，带上 threshold_value 属无谓触发。
 *
 * 为什么 upsert 用业务键而不是自选行 id：规则归属是 `symbol|market|venue|asset_type`，
 * 自选行只是入口之一（#3854），删自选不应带走规则。
 */
export function buildQuickViewAlertOps(args: {
  draft: QuickAlertDraft;
  item: {
    symbol: string;
    market?: string;
    venue?: string | null;
    asset_type?: string | null;
  };
  rules: Array<{
    id: number;
    alert_type: string;
    is_active: boolean;
  }>;
  effective: Record<
    "CHANGE_PCT" | "DRAWDOWN",
    {
      is_enabled: boolean;
      threshold_value: number;
      source: "item" | "family" | "off";
    }
  >;
}): AlertBatchOperation[] {
  const { draft, item, rules, effective } = args;
  const ops: AlertBatchOperation[] = [];

  const upsert = (
    alert_type: WatchlistAlertType,
    threshold_value: number,
    is_active: boolean
  ): AlertBatchOperation => ({
    op: "upsert",
    symbol: item.symbol,
    ...(item.market ? { market: item.market } : {}),
    ...(item.venue ? { venue: item.venue } : {}),
    ...(item.asset_type ? { asset_type: item.asset_type } : {}),
    alert_type,
    threshold_value,
    is_active
  });

  const ruleOf = (type: WatchlistAlertType) =>
    rules.find(rule => rule.alert_type === type);

  const collectPrice = (
    type: WatchlistAlertType,
    state: { enabled: boolean; value: number }
  ) => {
    if (state.enabled) {
      ops.push(upsert(type, state.value, true));
      return;
    }
    const existing = ruleOf(type);
    if (existing && existing.is_active !== false) {
      ops.push({ op: "patch", id: existing.id, is_active: false });
    }
  };

  const collectMagnitude = (type: "CHANGE_PCT" | "DRAWDOWN") => {
    const state = type === "CHANGE_PCT" ? draft.pct : draft.drawdown;
    if (state.enabled) {
      ops.push(upsert(type, state.value, true));
      return;
    }
    const existing = ruleOf(type);
    if (existing) {
      if (existing.is_active !== false) {
        ops.push({ op: "patch", id: existing.id, is_active: false });
      }
      return;
    }
    const eff = effective[type];
    if (eff.source === "family" && eff.is_enabled) {
      ops.push(upsert(type, eff.threshold_value, false));
    }
  };

  collectPrice("PRICE_UP", draft.priceUp);
  collectPrice("PRICE_DOWN", draft.priceDown);
  collectMagnitude("CHANGE_PCT");
  collectMagnitude("DRAWDOWN");
  return ops;
}
