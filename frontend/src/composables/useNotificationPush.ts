// 站内提醒（应用内弹窗）：轮询未读消息 → 新到的弹一条 ElNotification。
//
// 与消息盒的关系：**同一个未读口径**（`GET /api/notifications/`，已扣过期、已折叠），
// 不另算一套。弹过即记 id（本地），所以同一条不会反复弹；点弹窗即打开消息中心。
//
// 边界（写清楚，免得被读成站外推送）：
// - 只在**页面开着**时提醒（轮询）；关掉页面之后不补发 —— #508 站外推送未做；
// - 偏好（总开关 / 静音类别 / 轮询间隔）存云端 user_preferences（键见
//   `api/preferenceKeys.ts` 的 `NOTIFICATION_PUSH_PREFS`），换设备也一致；
// - 未登录 / 接口失败一律静默：提醒是增强项，不能把页面带崩。
import { onScopeDispose, watch } from "vue";
import { ElNotification } from "element-plus";
import router from "@/router";
import { getNotifications, type NotificationItem } from "@/api/notification";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";
import {
  DEFAULT_PUSH_PREFS,
  mergeSeenIds,
  normalizePushPrefs,
  pickPushable,
  pushBody,
  type NotificationPushPrefs
} from "@/utils/notificationPush";

/** 本地已弹记录（不上云：它记的是「这台设备弹过没」，不是用户偏好） */
const SEEN_STORAGE_KEY = "notification-push-seen";
/** 单次拉取条数：够覆盖几天的未读；多了也没意义（弹窗只取 3 条） */
const FETCH_LIMIT = 20;

const {
  value: prefs,
  load: loadPrefs,
  save: savePrefs
} = useSyncedPreference<NotificationPushPrefs>({
  cloudKey: PREFERENCE_KEYS.NOTIFICATION_PUSH_PREFS,
  localKey: "notification-push-prefs",
  store: "localStorage",
  normalize: normalizePushPrefs,
  defaultValue: DEFAULT_PUSH_PREFS
});

let loadStarted = false;

function ensureLoaded(): void {
  if (loadStarted) return;
  loadStarted = true;
  void loadPrefs();
}

function readSeen(): number[] | null {
  try {
    const raw = window.localStorage.getItem(SEEN_STORAGE_KEY);
    if (raw === null) return null;
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter((v): v is number => typeof v === "number")
      : null;
  } catch {
    return null;
  }
}

function writeSeen(ids: number[]): void {
  try {
    window.localStorage.setItem(SEEN_STORAGE_KEY, JSON.stringify(ids));
  } catch {
    // 本地写失败只影响去重，不影响弹窗本身
  }
}

function openCenter(): void {
  void router.push("/notifications");
}

function notifyOne(item: NotificationItem): void {
  ElNotification({
    title: item.title,
    message: pushBody(item),
    type: item.level === "P0" ? "warning" : "info",
    duration: item.level === "P0" ? 0 : 4500,
    onClick: openCenter
  });
}

/**
 * 启动站内弹窗轮询（只在 Layout 挂载点调一次，多挂一处就是两份轮询）。
 *
 * 三处触发：登录后立即一轮、偏好变化（改间隔 / 关总开关）即重排定时器、
 * 定时到点。关掉总开关 = 停表（不再请求接口）。
 */
export function useNotificationPush(): { stop: () => void } {
  ensureLoaded();

  let timer: ReturnType<typeof setInterval> | null = null;
  let inFlight = false;
  let stopped = false;

  const poll = async () => {
    if (inFlight || stopped) return;
    inFlight = true;
    try {
      const res = await getNotifications({
        unread_only: true,
        limit: FETCH_LIMIT
      });
      const items = res.data?.items ?? [];
      const stored = readSeen();
      // 首次运行（本地无记录）：把当前未读记为「已见」而不补弹 ——
      // 否则一进站就把历史积压全弹一遍，那是噪音不是提醒。
      if (stored === null) {
        writeSeen(items.map(i => i.id));
        return;
      }
      const picked = pickPushable(items, new Set(stored), prefs.value);
      picked.forEach(notifyOne);
      if (picked.length) {
        writeSeen(
          mergeSeenIds(
            stored,
            picked.map(i => i.id)
          )
        );
      }
    } catch (e) {
      console.debug("[notification-push] 轮询失败，静默跳过", e);
    } finally {
      inFlight = false;
    }
  };

  const clear = () => {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  };

  const restart = () => {
    clear();
    if (stopped || !prefs.value.enabled) return;
    timer = setInterval(() => void poll(), prefs.value.intervalSec * 1000);
    void poll();
  };

  const stopPrefWatch = watch(
    () => [prefs.value.enabled, prefs.value.intervalSec] as const,
    () => restart()
  );

  // 登录态不用在这里判：Layout 只在已登录（含演示身份）时渲染，账号失效的 401
  // 由 http 拦截器统一踢出登录页，届时本组件随 Layout 一起卸载、轮询自然停。
  restart();

  const stop = () => {
    stopped = true;
    clear();
    stopPrefWatch();
  };
  onScopeDispose(stop);

  return { stop };
}

/** 设置中心用：同一份云端偏好的读写入口（不启动轮询） */
export function useNotificationPushPrefs() {
  ensureLoaded();
  return { prefs, save: savePrefs };
}
