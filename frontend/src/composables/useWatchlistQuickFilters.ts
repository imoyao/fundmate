/**
 * 主界面类型快捷切换器的「外露类型」偏好（issue #1449；2026-12-15 收口进共享骨架）。
 *
 * 与 useWatchlistColumnVisibility 同一套路：
 * - **模块级单例**：筛选条与「自定义快捷筛选」弹窗共享同一份外露列表，保存即刷新切换器；
 * - **本地 localforage 先行**：进页先渲染本地缓存，不等网络，避免每次进页闪烁默认值；
 * - **云端 user_preferences 合并**：本地 ↔ 云端同步流水线已收口进
 *   `useSyncedPreference`（本地先行 + pickNewer 择新 + 单向收敛 + 用户动作才写盘），
 *   与列显隐 / 探市 banner / 指数条共用同一条通道，删除本文件内的手写副本；
 * - **常驻外显注入（#2199）**：股票 / 基金（PINNED_QUICK_TYPES）在应用与保存两条路径
 *   恒置于最前两位，云端 / 本地旧值缺 stock / fund 也会被补齐；
 * - 云端不可达 / 未登录（401）/ 数据损坏一律静默回退本地或默认值，
 *   偏好配置不应阻塞自选页。
 */
import { computed, type ComputedRef } from "vue";
import { PREFERENCE_KEYS } from "@/api/preferenceKeys";
import { useSyncedPreference } from "@/composables/useSyncedPreference";
import {
  QUICK_FILTERS_PREF_KEY,
  defaultQuickFilters,
  normalizeQuickFilters,
  type QuickFiltersSettings
} from "@/composables/watchlistQuickFilters";
import { PINNED_QUICK_TYPES } from "@/views/asset/watchlist/watchlistAssetTypes";

/**
 * 常驻外显注入（#2199 用户拍板）：股票 / 基金恒在外露列表最前两位。
 * 放在读取与应用路径而非 normalizeQuickFilters——校验函数保持纯，
 * 云端 / 本地旧值（缺 stock / fund 的历史配置）在每次读取时被补齐，
 * 不依赖存储侧是否已回写。已有 pinned 项会先剔除再前置，保证恰好占前两位不重复。
 */
function withPinned(filters: string[]): string[] {
  const pinned: readonly string[] = PINNED_QUICK_TYPES;
  const rest = filters.filter(t => !pinned.includes(t));
  return [...pinned, ...rest];
}

/** 校验/归一化：filters 非法或归一后为空 → null（该侧按无值处理） */
function normalizeSettings(raw: unknown): QuickFiltersSettings | null {
  const filters = normalizeQuickFilters(
    (raw as QuickFiltersSettings | null)?.filters
  );
  return filters ? { filters } : null;
}

/**
 * 双层同步骨架（本地 localforage + 云端 user_preferences）：模块级单例，
 * 筛选条与自定义弹窗共享同一份持久化状态。用户显式动作（弹窗保存）才 save。
 * ⚠️ 骨架返回的 `value` 是 Ref：解构后用 `.value` 读 T（普通对象返回不自动解包）。
 */
const {
  value: syncedSettings,
  load: loadSynced,
  save: saveSynced
} = useSyncedPreference<QuickFiltersSettings>({
  cloudKey: PREFERENCE_KEYS.WATCHLIST_QUICK_FILTERS,
  localKey: QUICK_FILTERS_PREF_KEY,
  normalize: normalizeSettings,
  defaultValue: { filters: defaultQuickFilters() }
});

/** 当前外露类型 key 列表（「全部」恒为首项，由渲染层拼接，不入偏好）。
 *  读取路径统一注入 pinned：本地 / 云端旧值缺 stock / fund 也被补齐。 */
const quickFilters: ComputedRef<string[]> = computed(() =>
  withPinned(syncedSettings.value.filters)
);

function setQuickFilters(next: string[]): void {
  // 注入 pinned 后再双写：持久化值本身也保证 stock/fund 恒在，旧端读到即完整
  const normalized = withPinned(
    normalizeQuickFilters(next) ?? defaultQuickFilters()
  );
  saveSynced({ filters: normalized });
}

export interface WatchlistQuickFilters {
  /** 当前外露类型 key 列表（「全部」恒为首项，由渲染层拼接，不入偏好） */
  quickFilters: ComputedRef<string[]>;
  /** 保存外露列表：归一化（去重 / 剔无效 / 空则回默认）后本地 + 云端双写 */
  setQuickFilters: (next: string[]) => void;
}

export function useWatchlistQuickFilters(): WatchlistQuickFilters {
  // 首次 use 才启动同步（与旧实现的 loadStarted 懒加载语义一致，单例 load 幂等）
  void loadSynced();
  return { quickFilters, setQuickFilters };
}
