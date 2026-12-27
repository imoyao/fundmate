/**
 * 云端用户偏好键**登记表**（唯一真相源，2026-12-15 方案 B）。
 *
 * WHY 集中登记：user_preferences 是通用 KV 通道（#1337），键名一散落到各
 * composable 里，就会出现「同一个配置两个键」「历史键被误改导致用户数据丢失」
 * 这类漂移。所有走 `GET/PUT /api/users/preferences/<key>/` 的键都必须在此登记，
 * 并同步维护 `docs/design/user-prefs-cloud-sync.md` 的键清单表格。
 *
 * 命名规范：`<域>-<对象>` 连字符小写；**仅当偏好语义整体重置**（老值不再兼容，
 * 需要老用户重新配置）才追加 `-vN` 版本段——改键名等于丢用户数据，禁止随手改。
 * 历史键（下划线命名）保留原样，不改不迁。
 */
export const PREFERENCE_KEYS = {
  /** 探市页「已登录引导」条的关闭状态（原 localStorage `explore:auth-guide-dismissed:v1`，2026-12-15 上云） */
  EXPLORE_AUTH_GUIDE_DISMISSED: "explore-auth-guide-dismissed",
  /** 自选页大盘指数条的个性化选择（原纯本地 localforage，2026-12-15 上云） */
  WATCHLIST_INDEX_BAR_SELECTION: "watchlist-index-bar-selection",
  /** 主界面类型快捷切换器的外露类型列表（#1449 历史键，下划线命名保留） */
  WATCHLIST_QUICK_FILTERS: "watchlist_quick_filters",
  /** 自选表格列显隐 + 顺序（#1337 历史键） */
  WATCHLIST_COLUMN_SETTINGS: "watchlist-column-settings",
  /** 站内提醒偏好：弹窗总开关 / 静音类别 / 轮询间隔（设置中心，2026-12-18） */
  NOTIFICATION_PUSH_PREFS: "notification-push-prefs",
  /** 账本精灵模型选择（系统 / 免费 / 自定义），由 /api/agent/model-selection/ 读写 */
  AGENT_MODEL_SELECTION: "agent-model-selection",
  /** 产品对比篮子（#1969，按品类分桶；值是 JSON 对象，不存裸数组） */
  COMPARE_BASKET: "compare-basket"
} as const;

export type PreferenceKey =
  (typeof PREFERENCE_KEYS)[keyof typeof PREFERENCE_KEYS];
