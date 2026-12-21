/**
 * 指数条「用户个性化选中 + 顺序」状态（#watchlist 指数个性化设置）。
 *
 * 模块级单例：IndexMarketBar（按选中渲染）与 IndexPersonalizationDialog（编辑）共享同一份，
 * 弹窗保存后顶栏即时重算，无需事件回传。
 *
 * 持久化：双层（2026-12-15 方案 B 上云）——本机 localforage（IndexedDB 优先，
 * 降级 localStorage）作缓存层 + 云端 user_preferences（key
 * `watchlist-index-bar-selection`，见 api/preferenceKeys.ts 登记表）作真相层。
 * 纯本地的旧方案在磁盘紧张时会被 Chromium 整站驱逐，用户配置「过几天蒸发」；
 * 上云后换设备 / 本地被清都能从服务端恢复。
 *
 * ## 为什么写盘放在 mutator 里，而不是 `watch(selected)`
 *
 * 旧版把落盘写成 `watch(selected, …)`，而那个 watcher 是在**组件 setup() 里**创建的
 * ——它绑在第一个调用方（IndexMarketBar）的 effect scope 上，**组件卸载时被一起 stop**。
 * 于是「关页签 / 右键刷新 / 登出清缓存」让自选页重挂载后，模块级状态还在（顶栏照常显示
 * 用户选的列表），但**再没有任何人把改动写进 IndexedDB**：保存看起来成功，刷新后回到旧值。
 * 这就是「指数设置存不住、很快被重置成默认列表」的根因。
 *
 * 现在写盘只发生在**用户动作**里（add/remove/move/setSelection/reset），与组件生命周期
 * 无关；读盘只负责「显示什么」，不再有第三个写入者。
 *
 * ## 读不到 ≠ 用户选了默认
 *
 * 读盘失败（IndexedDB 被清 / 被拦截 / 驱动降级）时只回落默认列表**用于显示**，
 * **不写盘**——把默认值落盘会把用户真实设置永久覆盖掉，且下一次读取再也拿不回来。
 * （云端同步骨架 useSyncedPreference 内建同样的语义：读不到只 apply 默认值，
 * 只有用户显式动作才触发三写。）
 */
import { computed, ref, watch, type Ref } from "vue";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";
import { MAX_INDEX_COUNT } from "@/views/asset/watchlist/composables/indexBarModel";
import {
  DEFAULT_INDEX_KEYS,
  type IndexCatalogEntry
} from "@/views/asset/watchlist/composables/indexCatalog";
import {
  filterValidKeys,
  indexCatalogByKey
} from "@/views/asset/watchlist/composables/indexCatalogRemote";

/** 本地缓存键（与云端键同名；历史数据是裸数组，信封兼容读取） */
const STORAGE_KEY = "watchlist-index-bar-selection";

/**
 * 偏好值形态：user_preferences 通道契约要求 JSON 对象（数组会被 422 拒收），
 * 故选中集包一层 `{ keys }` 而不是裸数组；顺序即展示顺序。
 * 校验/归一化：非法或截完为空 → null（视为没存过，回落默认用于显示、不写盘）；
 * 旧本地裸数组（上云前格式）兼容读取。
 */
interface IndexBarPref {
  keys: string[];
}

function normalizeSelection(raw: unknown): IndexBarPref | null {
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray((raw as IndexBarPref | null)?.keys)
      ? (raw as IndexBarPref).keys
      : null;
  if (!Array.isArray(list)) return null;
  const keys = filterValidKeys(list).slice(0, MAX_INDEX_COUNT);
  return keys.length ? { keys } : null;
}

/**
 * 双层同步（本地 localforage + 云端 user_preferences，合并策略与竞态守卫
 * 全部收口在共享骨架里）。
 * ⚠️ 骨架返回的 `value` 是 Ref：解构后用 `.value` 读 T（普通对象返回不自动解包）。
 */
const {
  value: syncedSelection,
  load: loadSynced,
  save: saveSynced
} = useSyncedPreference<IndexBarPref>({
  cloudKey: PREFERENCE_KEYS.WATCHLIST_INDEX_BAR_SELECTION,
  localKey: STORAGE_KEY,
  normalize: normalizeSelection,
  defaultValue: { keys: [...DEFAULT_INDEX_KEYS] }
});

/** 首次 use 才启动同步（旧实现的懒加载语义：加载晚于模块导入的测试/调用方也能命中） */
let loadStarted = false;

/** 当前选中指数 key（按展示顺序）；load 前为默认列表 */
const selected = computed(() => syncedSelection.value.keys);

/** 用户动作的唯一写入口：改内存 + 本地落盘 + 云端 PUT（与组件是否挂载无关） */
function commit(next: string[]): void {
  saveSynced({ keys: next });
}

export interface IndexBarSelection {
  /** 当前选中指数 key（按展示顺序） */
  selected: Ref<string[]>;
  /** 选中 key 对应的目录条目（按 selected 顺序；剔除脏 key） */
  selectedEntries: Ref<IndexCatalogEntry[]>;
  addIndex: (key: string) => void;
  removeIndex: (key: string) => void;
  /** 上移(-1) / 下移(+1)，用于弹窗内的排序 */
  moveIndex: (key: string, dir: -1 | 1) => void;
  /** 整体替换（弹窗「保存」时提交草稿） */
  setSelection: (keys: string[]) => void;
  resetToDefault: () => void;
}

export function useIndexBarSelection(): IndexBarSelection {
  if (!loadStarted) {
    loadStarted = true;
    void loadSynced();
  }

  const selectedEntries = ref<IndexCatalogEntry[]>([]);
  // selected → 目录条目（按序，剔除脏 key），供渲染与弹窗共用。
  // 这个 watcher 只做**派生显示**（脏了顶多渲染少一项），
  // 与写盘无关，故随组件卸载一并消失也无副作用。
  // 依赖里带上 indexCatalogByKey：#3854 起候选池可以远端追加，远端到货要重算一次，
  // 否则用户选了远端指数后顶栏不会出现（key 存在、条目还没注册）。
  watch(
    [selected, indexCatalogByKey],
    ([val]) => {
      const byKey = indexCatalogByKey.value;
      selectedEntries.value = val
        .map(k => byKey[k])
        .filter((e): e is IndexCatalogEntry => Boolean(e));
    },
    { immediate: true }
  );

  function addIndex(key: string): void {
    if (selected.value.length >= MAX_INDEX_COUNT) return;
    if (indexCatalogByKey.value[key] && !selected.value.includes(key)) {
      commit([...selected.value, key]);
    }
  }

  function removeIndex(key: string): void {
    if (!selected.value.includes(key)) return;
    commit(selected.value.filter(k => k !== key));
  }

  function moveIndex(key: string, dir: -1 | 1): void {
    const arr = [...selected.value];
    const i = arr.indexOf(key);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= arr.length) return;
    [arr[i], arr[j]] = [arr[j], arr[i]];
    commit(arr);
  }

  function setSelection(keys: string[]): void {
    const next = normalizeSelection(keys);
    // normalizeSelection 返回 { keys } 形态，commit 收裸数组统一包一层，防双重包装
    if (next) commit(next.keys);
  }

  function resetToDefault(): void {
    commit([...DEFAULT_INDEX_KEYS]);
  }

  return {
    selected,
    selectedEntries,
    addIndex,
    removeIndex,
    moveIndex,
    setSelection,
    resetToDefault
  };
}
