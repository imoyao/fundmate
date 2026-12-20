// src/api/notification.ts
// 站内通知（对齐后端 `app/domains/notification/views.py` 的端点）。
// 本文件的类型自持、不写进 `src/api/types.d.ts`——后者只放跨域共享实体，
// 单域专属类型放在各自 api 文件里（#965「类型集中」的收口约定）。
import { http } from "@/utils/http";

const BASE_URL = "/api/notifications/";

/** 通知级别（后端 `Notification.level` 注释口径）：P0 强 / P1 中 / P2 弱 */
export type NotificationLevel = "P0" | "P1" | "P2";

/** 通知归类（后端 `app/core/notification_categories.py` 的 NotificationCategory 枚举口径）：策略 / 自选 / 系统 / 调仓 / 报告 */
export type NotificationCategory =
  "strategy" | "watchlist" | "system" | "rebalance" | "report";

/** 自选提醒来源规则的一句话说明（后端 `notification_context` 派生） */
export interface NotificationRuleInfo {
  alert_type: string | null;
  /** 规则的一句话说明（如「到价提醒（涨到 1500 元）」） */
  label: string;
  /** item 单标规则 / family 家庭默认 / none 已无可停用规则 */
  scope: "item" | "family" | "none";
  rule_id: number | null;
  is_active: boolean;
  /** 是否允许在删除确认条里勾选关闭这条提醒 */
  can_stop: boolean;
  already_off: boolean;
  /** 勾选框文案；不可停用时为空串 */
  stop_label: string;
}

/** 自选提醒附带的规则 / 自选 / 持仓上下文；其余消息为 null */
export interface NotificationContext {
  in_watchlist: boolean;
  watchlist_item_id: number | null;
  watchlist_status: string | null;
  /** 是否仍持有该产品（确认关闭提醒时提示） */
  is_held: boolean;
  rule: NotificationRuleInfo;
}

/**
 * 单条站内通知，逐字段对齐后端 `notification_service.to_dict`。
 *
 * 合规红线：title / body 由后端产出，只陈述「某条规则被触发了」这一客观事实；
 * 前端**只陈列不加工**——禁止自行改写成「建议买入 / 建议卖出」一类建议语气
 * （后端 `notification_service` 模块 docstring 第 4 条）。
 */
export interface NotificationItem {
  id: number;
  level: NotificationLevel;
  category: NotificationCategory;
  /** 消息标题（后端限长 120） */
  title: string;
  /** 消息正文（后端限长 500，可为空）。**列表与浮层不渲染它**，只在详情/落地页出现 */
  body: string | null;
  /** 产生来源：allocation_deviation（配比偏离）/ strategy_signal（策略状态跃迁）等 */
  source_type: string;
  /** 来源业务键（多为标的代码），可为空 */
  source_key: string | null;
  is_read: boolean;
  /** ISO 字符串；后端无值时为 null */
  created_at: string | null;
  /** ISO 字符串；未读时为 null */
  read_at: string | null;
  /** 待办（需动手，不进「全部已读」）/ 提醒（读到即完） */
  kind: "todo" | "fyi";
  /** 落地页按钮文案；空串表示这条没有动作 */
  action_label: string;
  /** 落地页路径；null 表示没有可去的地方（后端契约上不应出现，防御分支） */
  action_path: string | null;
  /** 本条代表了几条（同一业务键的多次提醒已折叠） */
  collapse_count: number;
  /** 是否已超过 ttl（过期不计未读，只在归档可见） */
  expired: boolean;
  /** 自选提醒附带的规则 / 自选 / 持仓上下文（删除确认条与「不再提醒」用） */
  context?: NotificationContext | null;
}

/** 列表查询参数（对齐后端 `list_notifications` 的 query） */
export interface NotificationListParams {
  /** 只看未读，默认否 */
  unread_only?: boolean;
  /** 单页条数（按折叠后的分组计），后端钳制到 1~500，默认 50 */
  limit?: number;
}

/** `GET /api/notifications/` 的 data 信封 */
export interface NotificationListData {
  items: NotificationItem[];
  /** 本家庭通知总条数（分页用） */
  total: number;
  /** 未读**组数**：已扣过期、已按业务键折叠。红点、分段数字、列表共用这一个口径 */
  unread_count: number;
  /** 未读自选提醒触发组数（只读统计，与未读同源；提醒规则页签徽章用） */
  watchlist_alert_unread_count?: number;
  /** 三段计数：待办 / 提醒 / 归档。分段标签上的数字必须用它，不在本地 filter */
  counts?: { todo: number; fyi: number; archive: number };
  /** 首页横栏候选：最高优先级的 1 条未读，无未读时为 null */
  banner: NotificationItem | null;
}

/** `GET /api/notifications/` 的完整响应（http 已剥壳，这里是后端 JSON 原样） */
export interface NotificationListResponse {
  data: NotificationListData;
  message?: string;
}

/** `GET /api/notifications/unread-count/` 的完整响应 */
export interface UnreadCountResponse {
  data: {
    unread_count: number;
    /** 未读自选提醒触发组数（只读，与 unread_count 同源；提醒规则页签徽章用） */
    watchlist_alert_unread_count?: number;
  };
  message?: string;
}

/** `PATCH /api/notifications/<id>/read/` 的完整响应 */
export interface MarkReadResponse {
  data: {
    id: number;
    is_read: boolean;
  };
  message?: string;
}

/** `POST /api/notifications/read-all/` 的完整响应 */
export interface MarkAllReadResponse {
  data: {
    /** 本次被标记的条数，可能为 0（非错误） */
    marked: number;
  };
  message?: string;
}

/** `DELETE /api/notifications/<id>/` 的完整响应 */
export interface DeleteNotificationResponse {
  data: {
    id: number;
    /** 本次删除的原始行数（同折叠组一并删除） */
    deleted: number;
  };
  message?: string;
}

/** `POST /api/notifications/<id>/stop-rule/` 的完整响应 */
export interface StopNotificationRuleResponse {
  data: {
    stopped: boolean;
    scope: "item" | "family";
    alert_type: string;
    rule_id: number;
    deleted?: boolean;
  };
  message?: string;
}

/** `POST /api/notifications/clear-archive/` 的完整响应 */
export interface ClearArchiveResponse {
  data: {
    cleared: number;
  };
  message?: string;
}

/**
 * 通知列表（未读优先、新的在前），同时带回未读总数与首页横栏候选。
 * 对齐 `GET /api/notifications/`。
 */
export function getNotifications(params?: NotificationListParams) {
  return http.request<NotificationListResponse>("get", BASE_URL, {
    params: toQuery(params)
  });
}

/**
 * 仅未读条数——铃铛红点每进一次页面都要问，故独立于列表、后端也更轻。
 * 对齐 `GET /api/notifications/unread-count/`。
 */
export function getUnreadCount() {
  return http.request<UnreadCountResponse>("get", `${BASE_URL}unread-count/`);
}

/**
 * 标记单条已读（幂等）。不存在 / 不属于本家庭时后端返回 404。
 * 对齐 `PATCH /api/notifications/<id>/read/`。
 */
export function markNotificationRead(id: number) {
  return http.request<MarkReadResponse>("patch", `${BASE_URL}${id}/read/`);
}

/**
 * 全部标记已读，返回本次被标记条数。
 * 对齐 `POST /api/notifications/read-all/`。
 */
export function markAllNotificationsRead() {
  return http.request<MarkAllReadResponse>("post", `${BASE_URL}read-all/`);
}

/**
 * 删除消息（连同同业务键的折叠组）。待办不可删（后端 422）。
 * 删消息不默认删规则；关闭规则是独立的 `stopNotificationRule`。
 * 对齐 `DELETE /api/notifications/<id>/`。
 */
export function deleteNotification(id: number) {
  return http.request<DeleteNotificationResponse>(
    "delete",
    `${BASE_URL}${id}/`
  );
}

/**
 * 关闭产出这条自选提醒消息的规则（显式动作，仅在确认条勾选后调用）。
 * 对齐 `POST /api/notifications/<id>/stop-rule/`。
 */
export function stopNotificationRule(id: number) {
  return http.request<StopNotificationRuleResponse>(
    "post",
    `${BASE_URL}${id}/stop-rule/`
  );
}

/**
 * 清空归档：删除已读或过期的提醒；待办与未读提醒不动。
 * 对齐 `POST /api/notifications/clear-archive/`。
 */
export function clearNotificationsArchive() {
  return http.request<ClearArchiveResponse>(
    "post",
    `${BASE_URL}clear-archive/`
  );
}

/**
 * 布尔查询参数转字符串：后端 `_as_bool` 只认 '1'/'true'/'yes'/'on'，
 * 而 axios/qs 默认会把 true 序列化成 `unread_only=true`（能识别），
 * false 序列化成 `unread_only=false`（同样为假）——两端一致，但显式写成
 * '0'/'1' 是为了让 DevTools 里的查询串与实际语义一一对应，不受序列化器版本影响。
 */
function toQuery(params?: NotificationListParams) {
  if (!params) return undefined;
  const query: Record<string, string | number> = {};
  if (params.unread_only !== undefined) {
    query.unread_only = params.unread_only ? "1" : "0";
  }
  if (params.limit !== undefined) {
    query.limit = params.limit;
  }
  return query;
}
