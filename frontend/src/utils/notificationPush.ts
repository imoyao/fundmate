// 站内提醒（应用内弹窗）的纯逻辑层：偏好结构 + 该弹哪些条。
//
// WHY 单独一层：轮询 composable 要 `ElNotification` / 路由（挂载后才可用），
// 而「弹不弹这条」是纯判据（静音类别 / 已弹过 / 已过期），抽出来才能在 vitest
// （node 环境，无 DOM）里逐条钉住。与 `notificationDisplay.ts` 同一分工。
//
// 边界：**不做站外推送**（#508 未做）。这里的「提醒」= 用户正开着本站页面时，
// 页面上弹一条提示；关掉页面之后不会补发。文案仍由后端产出（只陈述事实），
// 本层不改写任何话术。
import type {
  NotificationCategory,
  NotificationItem
} from "@/api/notification";
import { toListItem } from "@/utils/notificationDisplay";

/** 一次轮询最多弹几条：弹窗是打断式提示，超过 3 条就成刷屏 */
export const MAX_PUSH_PER_POLL = 3;

/** 轮询间隔档位（秒）。上限 5 分钟：再慢就失去「提醒」的意义，不如只看红点 */
export const PUSH_INTERVAL_OPTIONS = [
  { label: "30 秒", value: 30 },
  { label: "1 分钟", value: 60 },
  { label: "5 分钟", value: 300 }
] as const;

/** 默认间隔（秒） */
export const DEFAULT_PUSH_INTERVAL = 60;

/** 后端 `NotificationCategory` 的中文名（设置中心勾选列表用） */
export const NOTIFICATION_CATEGORY_OPTIONS: ReadonlyArray<{
  value: NotificationCategory;
  label: string;
}> = [
  { value: "strategy", label: "策略" },
  { value: "watchlist", label: "自选" },
  { value: "system", label: "系统" },
  { value: "rebalance", label: "调仓" },
  { value: "report", label: "报告" }
];

const VALID_CATEGORIES: ReadonlyArray<NotificationCategory> =
  NOTIFICATION_CATEGORY_OPTIONS.map(o => o.value);

/** 提醒偏好（存 user_preferences 云端键 `notification-push-prefs`） */
export interface NotificationPushPrefs {
  /** 站内弹窗总开关 */
  enabled: boolean;
  /** 静音的类别：这些类别的消息仍进消息盒，只是不弹窗 */
  mutedCategories: NotificationCategory[];
  /** 轮询间隔（秒），取 `PUSH_INTERVAL_OPTIONS` 之一 */
  intervalSec: number;
}

export const DEFAULT_PUSH_PREFS: NotificationPushPrefs = {
  enabled: true,
  mutedCategories: [],
  intervalSec: DEFAULT_PUSH_INTERVAL
};

/**
 * 校验 / 归一化云端或本地读到的偏好值。返回 null = 该侧无有效值（按无值处理）。
 *
 * 只收合法类别与合法档位：脏值丢弃而不是让整份偏好失效——结构演进加可选字段时
 * 旧端仍可用（与 `useSyncedPreference` 的兼容契约一致）。
 */
export function normalizePushPrefs(raw: unknown): NotificationPushPrefs | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const obj = raw as Partial<NotificationPushPrefs>;
  const muted = Array.isArray(obj.mutedCategories)
    ? obj.mutedCategories.filter(
        (c): c is NotificationCategory =>
          typeof c === "string" &&
          VALID_CATEGORIES.includes(c as NotificationCategory)
      )
    : [];
  const intervalSec =
    typeof obj.intervalSec === "number" &&
    PUSH_INTERVAL_OPTIONS.some(o => o.value === obj.intervalSec)
      ? obj.intervalSec
      : DEFAULT_PUSH_INTERVAL;
  return {
    enabled: typeof obj.enabled === "boolean" ? obj.enabled : true,
    mutedCategories: Array.from(new Set(muted)),
    intervalSec
  };
}

const LEVEL_ORDER: Record<string, number> = { P0: 0, P1: 1, P2: 2 };

/**
 * 这一轮该弹哪几条：未读、未过期、未弹过、且类别没被静音。
 *
 * 排序与首页横栏同口径（级别高者先、同级新者先），截到 `max` 条。
 */
export function pickPushable(
  items: NotificationItem[],
  seenIds: ReadonlySet<number>,
  prefs: Pick<NotificationPushPrefs, "mutedCategories">,
  max: number = MAX_PUSH_PER_POLL
): NotificationItem[] {
  const muted = new Set<string>(prefs.mutedCategories ?? []);
  const fresh = items.filter(
    item =>
      !item.is_read &&
      !item.expired &&
      !seenIds.has(item.id) &&
      !muted.has(item.category)
  );
  fresh.sort(
    (a, b) =>
      (LEVEL_ORDER[a.level] ?? 9) - (LEVEL_ORDER[b.level] ?? 9) || b.id - a.id
  );
  return fresh.slice(0, Math.max(1, max));
}

/** 弹窗正文：与消息盒同一套摘要口径（正文首句，压成一行） */
export function pushBody(item: NotificationItem): string {
  return toListItem(item).description;
}

/** 已弹条目的记忆上限：只用来判「这条弹过没」，留最近若干条足够 */
export const SEEN_IDS_LIMIT = 300;

/** 合并已弹集合（既有 ∪ 本轮见到的），按上限裁剪（保留较大的 id，即较新的） */
export function mergeSeenIds(
  existing: ReadonlyArray<number>,
  current: ReadonlyArray<number>,
  limit: number = SEEN_IDS_LIMIT
): number[] {
  const merged = Array.from(new Set([...existing, ...current]));
  merged.sort((a, b) => a - b);
  return merged.length > limit ? merged.slice(merged.length - limit) : merged;
}
