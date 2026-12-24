import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

/**
 * 自选提醒（到价 / 单日跌幅 / 回撤）。
 *
 * 对齐后端 `domains/watchlist/alert_views.py`：
 * - 阈值一律由前端下发，后端只有默认值（`defaults`），不在后端写死；
 * - 家庭默认口径（`settings`）与逐标的规则（`rules`）是两层：
 *   单标的规则「存在但停用」= 该标的关掉这类提醒，即使家庭默认开着。
 */

export type WatchlistAlertType =
  | "PRICE_UP"
  | "PRICE_DOWN"
  | "CHANGE_PCT"
  | "CHANGE_UP"
  | "DRAWDOWN"
  | "HOLDING_RETURN_UP"
  | "HOLDING_RETURN_DOWN";

/** 幅度类（可在家庭默认里配置的类型；到价与持有收益率是逐标的） */
export type WatchlistMagnitudeType = "CHANGE_PCT" | "CHANGE_UP" | "DRAWDOWN";

export interface WatchlistAlertRule {
  id: number;
  /** 兼容列：有对应自选行时才写；规则可只挂在持仓上（#3854），故可能为 null */
  item_id: number | null;
  alert_type: WatchlistAlertType;
  /** 到价：元；幅度/持有收益率：百分比正数（5 表示 5%） */
  threshold_value: number;
  is_active: boolean;
  last_triggered_at: string | null;
  /** 再次提醒步进（百分点，仅持有收益率类） */
  step_pct?: number | null;
  /** 上次触发时的持有收益率（%，步进状态机） */
  last_triggered_value?: number | null;
  /** 业务键四段（#3854）：规则归属，不依赖自选条目 */
  symbol: string;
  market: string;
  venue: string;
  asset_type: string;
  name?: string;
}

/** 单标的生效口径：item=自有规则；family=沿用家庭默认；off=关闭 */
export interface WatchlistAlertEffective {
  is_enabled: boolean;
  threshold_value: number;
  window_days: number | null;
  source: "item" | "family" | "off";
}

export interface WatchlistAlertDefaults {
  threshold_value: number;
  window_days: number | null;
  level: string;
}

export interface WatchlistAlertSettingsItem {
  alert_type: WatchlistMagnitudeType;
  is_enabled: boolean;
  threshold_value: number;
  window_days: number | null;
  level: string;
  is_customized: boolean;
}

export interface WatchlistAlertSettingsPayload {
  items: WatchlistAlertSettingsItem[];
  defaults: Record<WatchlistMagnitudeType, WatchlistAlertDefaults>;
}

/** 持仓与持有收益率快照（overview 下发；无持仓时 has_holding=false） */
export interface WatchlistAlertHolding {
  has_holding: boolean;
  quantity: number | null;
  cost_price: number | null;
  return_pct: number | null;
}

/** 最近触发记录（`GET /api/watchlist/alerts/history/`） */
export interface WatchlistAlertHistoryItem {
  id: number;
  title: string;
  body: string | null;
  level: string;
  source_key: string | null;
  created_at: string | null;
  is_read: boolean;
}

export interface WatchlistItemAlerts {
  item: {
    id: number;
    symbol: string;
    name: string;
    market?: string;
    asset_type?: string | null;
    venue?: string | null;
  };
  rules: WatchlistAlertRule[];
  effective: Record<WatchlistMagnitudeType, WatchlistAlertEffective>;
  quote: {
    latest: number | null;
    prev: number | null;
    window_high: number | null;
    as_of: string | null;
  };
  defaults: Record<WatchlistMagnitudeType, WatchlistAlertDefaults>;
}

export function getItemAlerts(itemId: number) {
  return http.request<ApiResponse<WatchlistItemAlerts>>(
    "get",
    `/api/watchlist/items/${itemId}/alerts/`
  );
}

export function upsertItemAlert(
  itemId: number,
  data: {
    alert_type: WatchlistAlertType;
    threshold_value: number;
    is_active?: boolean;
    step_pct?: number | null;
  }
) {
  return http.request<ApiResponse<WatchlistAlertRule>>(
    "post",
    `/api/watchlist/items/${itemId}/alerts/`,
    { data }
  );
}

export function patchAlert(
  alertId: number,
  data: {
    threshold_value?: number;
    is_active?: boolean;
    step_pct?: number | null;
  }
) {
  return http.request<ApiResponse<WatchlistAlertRule>>(
    "patch",
    `/api/watchlist/alerts/${alertId}/`,
    { data }
  );
}

export function deleteAlert(alertId: number) {
  return http.request<ApiResponse<{ id: number; deleted: boolean }>>(
    "delete",
    `/api/watchlist/alerts/${alertId}/`
  );
}

export function getAlertSettings() {
  return http.request<ApiResponse<WatchlistAlertSettingsPayload>>(
    "get",
    "/api/watchlist/alerts/settings/"
  );
}

export function updateAlertSettings(
  items: Array<{
    alert_type: WatchlistMagnitudeType;
    is_enabled: boolean;
    threshold_value: number;
    window_days?: number | null;
  }>
) {
  return http.request<ApiResponse<WatchlistAlertSettingsPayload>>(
    "put",
    "/api/watchlist/alerts/settings/",
    { data: { items } }
  );
}

/** 提醒中心一览里的报价快照（缺字段一律 null，不拿 0 兜底） */
export interface WatchlistAlertQuote {
  latest: number | null;
  prev: number | null;
  window_high: number | null;
  as_of: string | null;
}

/** 提醒中心一览的一行（`GET /api/alerts/overview/`，旧路径同形） */
export interface WatchlistAlertOverviewRow {
  item: {
    /** 自选行 id；**只有持仓、没有自选行时为 null**（#3854），行身份一律用 `key` */
    id: number | null;
    /** 行身份：`symbol|market|venue|asset_type`（前端拿它做 key / 展开集合） */
    key: string;
    symbol: string;
    name: string;
    market: string;
    asset_type?: string | null;
    venue?: string | null;
    /** 预设模板分类：stock / mixed / bond（后端按资产类型 + 基金类型推断） */
    preset_category?: "stock" | "mixed" | "bond" | null;
    /**
     * 这一行从哪来：自选 / 只有持仓 / 只有规则（`alert`，源 CNB #1877：
     * 既不在自选也不在持仓，但已有提醒规则——读与扫描路径要能看见它）。
     */
    source: "watchlist" | "holding" | "alert";
  };
  rules: WatchlistAlertRule[];
  effective: Record<WatchlistMagnitudeType, WatchlistAlertEffective>;
  quote: WatchlistAlertQuote;
  holding?: WatchlistAlertHolding | null;
  /** 该品类是否有行情（经理 / 投顾组合没有 ⇒ 不渲染「距现价多远」） */
  has_quote: boolean;
}

/** 提醒条数配额（源 CNB #1684：免费 10 条、付费不限） */
export interface WatchlistAlertQuota {
  used: number;
  /** `null` = 不限（付费家庭） */
  limit: number | null;
  remaining: number | null;
  is_paid: boolean;
}

export interface WatchlistAlertOverview {
  items: WatchlistAlertOverviewRow[];
  settings: WatchlistAlertSettingsItem[];
  defaults: Record<WatchlistMagnitudeType, WatchlistAlertDefaults>;
  quota: WatchlistAlertQuota;
}

/**
 * 提醒中心全貌（只读，不触发扫描——扫描已由 `watchlist_alert` 日跑 job 承担）。
 * 与 `getAlertSettings` 的区别：这里一次带齐「自选 ∪ 持仓 + 规则 + 生效口径 + 报价」。
 */
export function getAlertOverview() {
  return http.request<ApiResponse<WatchlistAlertOverview>>(
    "get",
    "/api/alerts/overview/"
  );
}

/**
 * **单标的**提醒详情（产品详情页用，源 #3934）。
 *
 * 与 `getAlertOverview`（提醒中心全貌）是两个端点，不是一个端点的两种形态：
 * 这里按业务键取一个标的的 rules / effective / quote / holding，
 * **不要求它在自选或持仓里**——详情页上的标的可能两者都不是，用户仍可给它设规则
 * （#3854 起的业务键归属）。
 */
export function getAlertTargetFor(data: {
  symbol: string;
  market?: string;
  venue?: string;
  asset_type?: string | null;
}) {
  return http.request<ApiResponse<WatchlistAlertOverviewRow>>(
    "get",
    "/api/alerts/target/",
    {
      params: {
        symbol: data.symbol,
        ...(data.market ? { market: data.market } : {}),
        ...(data.venue ? { venue: data.venue } : {}),
        ...(data.asset_type ? { asset_type: data.asset_type } : {})
      }
    }
  );
}

/** 业务键建规则的入参（#3854）：不要求存在自选行 */
export interface AlertBusinessKey {
  symbol: string;
  market?: string;
  venue?: string;
  asset_type?: string | null;
}

/**
 * 按业务键新建 / 覆盖规则（`POST /api/alerts/`）。
 * 客户端不再「先加入自选再设提醒」——规则挂在标的上，删自选也不会丢。
 */
export function upsertAlert(
  data: AlertBusinessKey & {
    alert_type: WatchlistAlertType;
    threshold_value: number;
    is_active?: boolean;
    step_pct?: number | null;
  }
) {
  return http.request<ApiResponse<WatchlistAlertRule>>("post", "/api/alerts/", {
    data
  });
}

/**
 * 批量套用预设模板（`POST /api/alerts/preset-apply/`，源 CNB #1877 P2）。
 *
 * 此前前端 `for 标的 × for 规则 await upsertAlert` 串行发请求（选 50 只 = 150 次往返），
 * 弹窗只能一直转圈。后端一个事务做完全部写入，且**只补空缺**（已有同类规则跳过）。
 * 配额超限整批回滚并返回 429 / error_code 3006。
 */
export interface PresetApplyTarget {
  symbol: string;
  market?: string;
  venue?: string;
  asset_type?: string | null;
}

export interface PresetApplyRuleInput {
  alert_type: WatchlistAlertType;
  threshold_value: number;
}

export interface PresetApplyResult {
  /** 真的写进去了至少一条规则的标的数 */
  applied_items: number;
  /** 新建的规则条数 */
  created: number;
  /** 因「已有同类规则」跳过的条数（含停用 / 已触发） */
  skipped: number;
  /** 因「该品类没有行情」跳过的条数（不整批失败） */
  skipped_unsupported: number;
}

export function applyPresetBatch(data: {
  targets: PresetApplyTarget[];
  rules: PresetApplyRuleInput[];
}) {
  return http.request<ApiResponse<PresetApplyResult>>(
    "post",
    "/api/alerts/preset-apply/",
    { data }
  );
}

/**
 * 提醒规则批量操作（`POST /api/alerts/batch/`，一次请求 + 一个事务）。
 *
 * 起因：抽屉保存曾串行发 4 个 POST（每行一次往返 + 一次鉴权），卡片级
 * 「全部停用 / 全部启用 / 全部删除」若逐条发请求则是 N 次往返。
 * 服务端逐条按同一套口径执行，任一条校验 / 配额失败**整批回滚**。
 */
export type AlertBatchOperation =
  | {
      op: "upsert";
      symbol: string;
      market?: string;
      venue?: string;
      asset_type?: string | null;
      alert_type: WatchlistAlertType;
      threshold_value: number;
      is_active?: boolean;
      step_pct?: number | null;
    }
  | {
      op: "patch";
      id: number;
      threshold_value?: number;
      is_active?: boolean;
      step_pct?: number | null;
    }
  | { op: "delete"; id: number };

export interface AlertBatchResult {
  /** 真正执行成功的操作条数（upsert 恒计；patch / delete 命中本家庭行才计） */
  applied: number;
  /** patch / delete 指向不存在的行（或不属于本家庭）而跳过的条数 */
  skipped: number;
}

export function applyAlertBatch(operations: AlertBatchOperation[]) {
  return http.request<ApiResponse<AlertBatchResult>>(
    "post",
    "/api/alerts/batch/",
    { data: { operations } }
  );
}

/** 最近触发记录（只读，取本家庭 watchlist_alert 来源的站内通知） */
export function getAlertHistory(limit = 20) {
  return http.request<
    ApiResponse<{ items: WatchlistAlertHistoryItem[]; limit: number }>
  >("get", "/api/watchlist/alerts/history/", { params: { limit } });
}

// ── 事件提醒（#3982：基金经理变更）──
//
// 与阈值类提醒**分表分端点**：事件没有阈值也没有窗口，硬塞进 `threshold_value` 会让
// 「阈值这一列真的有业务含义」这个前提失效。三条端点对应的语义：
//   `/events/`         家庭默认开关（缺行 = 后端默认**关闭**）
//   `/events/target/`  逐标的覆盖（存在且停用 = 该标的关掉，即使家庭默认开着）

export type WatchlistEventType = "MANAGER_CHANGE";

export interface WatchlistEventSetting {
  event_type: WatchlistEventType;
  /** 人读标签（`基金经理变更`）——文案由后端给，前端不再存第二份 */
  label: string;
  is_enabled: boolean;
  /** 通知级别（P2：知道就行，不需要立刻处理） */
  level: string;
  /** 用户有没有改过（false = 显示的是后端默认值） */
  is_customized: boolean;
}

export interface WatchlistEventSettingsPayload {
  items: WatchlistEventSetting[];
  /** 后端支持的事件类型全集：前端不自造 list，加类型只改后端 */
  types: WatchlistEventType[];
}

/** 单个标的的事件提醒口径（`is_active` 是**生效值**，不是订阅行本身的值） */
export interface WatchlistEventTarget {
  event_type: WatchlistEventType;
  label: string;
  is_active: boolean;
  /** 有没有逐标的覆盖行（false = 跟随家庭默认） */
  is_override: boolean;
  family_default: boolean;
}

export function getAlertEvents() {
  return http.request<ApiResponse<WatchlistEventSettingsPayload>>(
    "get",
    "/api/alerts/events/"
  );
}

export function updateAlertEvents(
  items: { event_type: WatchlistEventType; is_enabled: boolean }[]
) {
  return http.request<ApiResponse<{ items: WatchlistEventSetting[] }>>(
    "put",
    "/api/alerts/events/",
    { data: { items } }
  );
}

export function getAlertEventTarget(
  data: AlertBusinessKey & { event_type?: WatchlistEventType }
) {
  return http.request<ApiResponse<WatchlistEventTarget>>(
    "get",
    "/api/alerts/events/target/",
    {
      params: {
        symbol: data.symbol,
        ...(data.market ? { market: data.market } : {}),
        ...(data.venue ? { venue: data.venue } : {}),
        ...(data.asset_type ? { asset_type: data.asset_type } : {}),
        ...(data.event_type ? { event_type: data.event_type } : {})
      }
    }
  );
}

export function saveAlertEventTarget(
  data: AlertBusinessKey & {
    event_type?: WatchlistEventType;
    is_active: boolean;
  }
) {
  return http.request<ApiResponse<WatchlistEventTarget>>(
    "post",
    "/api/alerts/events/target/",
    { data }
  );
}
