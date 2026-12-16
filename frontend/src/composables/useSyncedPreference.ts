/**
 * 云端用户偏好「本地缓存 ↔ user_preferences 云端」通用同步骨架（2026-12-15 方案 B）。
 *
 * WHY 抽共享 composable：列显隐（useWatchlistColumnVisibility）与快捷筛选
 * （useWatchlistQuickFilters）各自手写了同一套「本地先行 + pickNewer 择新 +
 * 单向收敛」流水线；banner 关闭态、指数条选择上云（2026-12-15）是第三、第四处，
 * 再各抄一遍就是四份漂移源。收口为泛型骨架后，接入方只需提供
 * cloudKey / localKey / normalize / defaultValue 四个参数，时序行为全在这里统一。
 *
 * 时序契约（与既有两处实现逐条对齐，替换时行为不变）：
 * 1. load()：先应用本地（不阻塞渲染）→ 拉云端 → pickNewer「最近修改时间取胜」：
 *    - 云端胜 → 应用云端值并回写本地（带云端时间戳，下次合并可比）；
 *    - 本地胜且两侧时间戳不等 → 云端 PUT 回传一次（单向收敛，不做同步环）；
 *    - 云端无值且本地有 → 本地值上云（老用户首访迁移，无感抢救）；
 * 2. save()：**仅限用户显式动作**调用（不做 watch 自动同步，防接口风暴）；
 *    内存生效 → 本地写（带本地时间戳）→ 云端 PUT（fire-and-forget，静默失败）；
 * 3. 异步竞态：load 未返回时用户已 save（userTouched）→ 丢弃迟到的本地/云端应用，
 *    绝不用旧值覆盖用户刚做的选择（指数条「保存后回到旧值」的历史根因）；
 * 4. 读写失败一律静默降级：云端不可达 / 未登录（401）时本地照常生效，
 *    偏好配置不应阻塞任何页面；值损坏（normalize 返回 null）按无值处理。
 *
 * 本地介质：`localForage`（IndexedDB，结构化偏好默认）或 `localStorage`
 * （轻量开关，同步首读避免「已关闭的提示条闪现」）。本地格式统一为
 * `{ value, updated_at }` 信封；旧数据两种形态兼容——值对象自带 updated_at 的
 * 扁平格式沿用其时钟做合并（否则老用户「本地较新」会被旧云端值反向覆盖），
 * 其余裸值（布尔 / 数组）按 ts=0（云端若有值必然胜出，云端无值则上云迁移）。
 *
 * 键名必须在 `api/preferenceKeys.ts` 登记表登记（唯一真相源），禁止就地编键。
 */
import { ref, type Ref } from "vue";
import { localForage } from "@/utils/localforage";
import { getUserPreference, putUserPreference } from "@/api/userPreference";
import { pickNewer, type PrefStamp } from "@/composables/watchlistColumnPrefs";

/** 单侧偏好值超过 2KB 时 dev 告警：云端偏好只存用户显式选择的增量，不存全量推导 */
const MAX_VALUE_BYTES = 2048;

export interface SyncedPreferenceOptions<T> {
  /** 云端键（须在 `api/preferenceKeys.ts` 登记表登记） */
  cloudKey: string;
  /** 本地缓存键（历史键原样保留；仅语义整体重置才换键名） */
  localKey: string;
  /** 校验/归一化：返回 null 视为该侧无有效值（损坏数据不锁死页面） */
  normalize: (raw: unknown) => T | null;
  /** 无任何存储时的回落值 */
  defaultValue: T;
  /** 本地介质：默认 localForage（IndexedDB）；轻量开关可传 "localStorage" */
  store?: "localForage" | "localStorage";
}

export interface SyncedPreference<T> {
  /** 当前生效值（本地 / 云端 / 默认三路汇合后的结果；load 前为 defaultValue） */
  value: Ref<T>;
  /** 启动同步：幂等（内部 once 守卫），模块单例在首次 use 时调用一次 */
  load: () => Promise<void>;
  /** 用户显式动作的唯一写入口：内存 + 本地 + 云端三写（云端静默失败） */
  save: (next: T) => void;
}

/** 本地信封格式（2026-12-15 起统一；旧版裸值由 stampFrom 兼容） */
interface LocalEnvelope<T> {
  value: T;
  updated_at: number;
}

function isEnvelope(x: unknown): x is LocalEnvelope<unknown> {
  return (
    typeof x === "object" &&
    x !== null &&
    "value" in x &&
    "updated_at" in x &&
    typeof (x as LocalEnvelope<unknown>).updated_at === "number"
  );
}

/**
 * 旧版扁平格式检测：列显隐 / 快捷筛选的历史本地数据是「值对象自带 updated_at
 * 字段」（无 value 包裹层）。沿用其时钟做合并依据——若按裸值 ts=0 处理，
 * 「本地比云端新」的老用户会在首访被旧云端值反向覆盖（watchlistQuickFilters
 * spec 钉住的迁移契约）。
 */
function legacyFlatTs(parsed: unknown): number | null {
  if (
    typeof parsed === "object" &&
    parsed !== null &&
    !("value" in parsed) &&
    "updated_at" in parsed &&
    typeof (parsed as { updated_at: unknown }).updated_at === "number"
  ) {
    return (parsed as { updated_at: number }).updated_at;
  }
  return null;
}

/** 服务端时间戳（ISO 字符串）→ ms epoch；解析失败按 0（视为「很久没改」，本地胜） */
function serverTs(iso: string | null | undefined): number {
  if (!iso) return 0;
  const ts = Date.parse(iso);
  return Number.isFinite(ts) ? ts : 0;
}

export function useSyncedPreference<T>(
  options: SyncedPreferenceOptions<T>
): SyncedPreference<T> {
  const { cloudKey, localKey, normalize, defaultValue } = options;
  const store = options.store ?? "localForage";

  const value = ref(defaultValue) as Ref<T>;
  let loadStarted = false;
  /** 本会话内用户是否已显式 save 过（竞态守卫，见模块 docstring 第 3 条） */
  let userTouched = false;

  function warn(what: string, err: unknown): void {
    console.warn(`[pref:${cloudKey}] ${what}`, err);
  }

  /** 一份读到的原始值 → 带时间戳快照；损坏返回 null。
   *  三种本地形态兼容：信封（新）→ value/updated_at；
   *  扁平旧值（值对象自带 updated_at）→ 沿用其时钟；
   *  其余裸值（布尔 / 数组等）→ ts=0（云端若有值必然胜出，无值则迁移上云）。 */
  function stampFrom(parsed: unknown): PrefStamp<T> | null {
    let raw: unknown = parsed;
    let ts = 0;
    if (isEnvelope(parsed)) {
      raw = parsed.value;
      ts = parsed.updated_at;
    } else {
      const flatTs = legacyFlatTs(parsed);
      if (flatTs !== null) ts = flatTs;
    }
    const settings = normalize(raw);
    if (settings === null) return null;
    return { settings, ts };
  }

  /** localStorage 介质：同步读（首帧即生效，提示条不闪现） */
  function readLocalSync(): PrefStamp<T> | null {
    try {
      const raw = window.localStorage.getItem(localKey);
      if (raw == null) return null;
      return stampFrom(JSON.parse(raw));
    } catch (err) {
      warn("本地读取失败，按无偏好处理", err);
      return null;
    }
  }

  /** localForage 介质：异步读 */
  async function readLocalAsync(): Promise<PrefStamp<T> | null> {
    try {
      const parsed = await localForage().getItem<unknown>(localKey);
      if (parsed == null) return null;
      return stampFrom(parsed);
    } catch (err) {
      warn("本地读取失败，按无偏好处理", err);
      return null;
    }
  }

  /** 本地信封写盘；失败只告警不抛（会话内已生效，本地只是缓存层） */
  function writeLocal(settings: T, ts: number): void {
    const envelope: LocalEnvelope<T> = { value: settings, updated_at: ts };
    if (store === "localStorage") {
      try {
        window.localStorage.setItem(localKey, JSON.stringify(envelope));
      } catch (err) {
        warn("本地写入失败", err);
      }
      return;
    }
    localForage()
      .setItem(localKey, envelope)
      .catch((err: unknown) => warn("本地写入失败", err));
  }

  /** 上云（fire-and-forget）：云端不可达 / 未登录不影响会话内生效（本地已写） */
  function pushCloud(settings: T): void {
    putUserPreference(cloudKey, settings).catch((err: unknown) => {
      warn("云端写入失败（本地已生效）", err);
    });
  }

  // localStorage 介质先做一次同步首读：值已在本地时首帧即为用户偏好，无闪烁
  if (store === "localStorage") {
    const local = readLocalSync();
    if (local) value.value = local.settings;
  }

  async function load(): Promise<void> {
    if (loadStarted) return;
    loadStarted = true;

    const local =
      store === "localStorage" ? readLocalSync() : await readLocalAsync();
    if (local && !userTouched) value.value = local.settings;

    let cloudStamp: PrefStamp<T> | null = null;
    let cloudAbsent = false; // GET 成功且服务端明确无值（≠ 网络失败，≠ 值损坏）
    try {
      const res = await getUserPreference<unknown>(cloudKey);
      const cloud = res?.data;
      if (cloud == null) {
        cloudAbsent = true;
      } else {
        const settings = normalize(cloud.value);
        if (settings !== null) {
          cloudStamp = { settings, ts: serverTs(cloud.updated_at) };
        }
        // 云端值损坏（normalize 为 null）≠ 云端无值：不迁移、不覆盖，维持本地
      }
    } catch {
      // 未登录（401） / 网络失败：本地配置照常生效，不迁移上云
      return;
    }

    if (userTouched) return; // 迟到的云端值不覆盖用户刚做的选择（save 已收敛云端）

    if (!cloudStamp) {
      // 云端确无值：本地有则回传一次，首访迁移上云；损坏则维持现状
      if (cloudAbsent && local) pushCloud(local.settings);
      return;
    }

    const winner = pickNewer(local, cloudStamp);
    if (!winner) return;
    value.value = winner.settings;
    if (winner === cloudStamp) {
      // 云端更新：落到本地（带上云端时间戳，保证下次合并可比）
      writeLocal(winner.settings, cloudStamp.ts);
    } else if (local && cloudStamp.ts !== local.ts) {
      // 本地更新：回传云端（单向收敛一次，不做同步环）
      pushCloud(local.settings);
    }
  }

  function save(next: T): void {
    userTouched = true;
    value.value = next;
    if (import.meta.env.DEV) {
      const size = JSON.stringify(next)?.length ?? 0;
      // 云端契约（backend PreferenceUpsert）：value 必须是 JSON 对象，标量/数组被 422 拒收
      if (next === null || typeof next !== "object" || Array.isArray(next)) {
        warn(
          "偏好值不是 JSON 对象——user_preferences 通道拒收标量/数组，请包一层对象（如 { keys: [...] }）",
          undefined
        );
      } else if (size > MAX_VALUE_BYTES) {
        warn(
          `偏好值 ${size}B 超过 ${MAX_VALUE_BYTES}B 上限——云端偏好只存用户显式选择的增量，请检查是否误存全量推导`,
          undefined
        );
      }
    }
    writeLocal(next, Date.now());
    pushCloud(next);
  }

  return { value, load, save };
}
