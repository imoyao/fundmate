/**
 * 提醒中心取数与页面状态（源 CNB #1684）。
 *
 * 四件事分开：① 拉一览（只读，不触发扫描）② 改家庭默认 ③ 改单标的规则
 * ④ 添加预警（选一只不在自选里的标的 → 先入自选再设规则）。
 * 写动作成功后**重拉一次**（家庭默认改了会影响所有「沿用默认」的标的，前端不复算）。
 */
import { computed, reactive, ref } from "vue";
import {
  getAlertOverview,
  patchAlert,
  updateAlertSettings,
  upsertItemAlert,
  type WatchlistAlertOverviewRow,
  type WatchlistAlertQuota,
  type WatchlistAlertType,
  type WatchlistMagnitudeType
} from "@/api/watchlistAlerts";
import { createWatchlistItem } from "@/api/watchlist";
import {
  filterAlertRows,
  isConfiguredRow,
  type AlertListFilter
} from "../alertCenterModel";

export function useAlertCenter() {
  const rows = ref<WatchlistAlertOverviewRow[]>([]);
  const loading = ref(false);
  const saving = ref(false);
  const failed = ref(false);
  /** 列表筛选：**默认只看已设提醒**（用户 2026-12-19：「只显示已配置预警项」） */
  const listFilter = ref<AlertListFilter>("configured");
  /** 已展开的标的 id 集合（`item.id`） */
  const expanded = ref<number[]>([]);
  /** 条数配额（免费 10 条 / 付费不限），后端随 overview 下发 */
  const quota = ref<WatchlistAlertQuota | null>(null);

  /** 家庭默认草稿（两个幅度类；到价是逐标的，不在默认里） */
  const family = reactive({
    CHANGE_PCT: { is_enabled: false, threshold_value: 5 },
    DRAWDOWN: { is_enabled: false, threshold_value: 10, window_days: 60 }
  });

  const configuredCount = computed(
    () => rows.value.filter(isConfiguredRow).length
  );

  const visibleRows = computed(() =>
    filterAlertRows(rows.value, listFilter.value)
  );

  /** 添加预警的回填池：**还没有任何生效规则**的自选（添加弹窗「自选」页签用） */
  const alertlessRows = computed(() =>
    rows.value.filter(r => !isConfiguredRow(r))
  );

  function fillFamilyFrom(
    settings: {
      alert_type: string;
      is_enabled: boolean;
      threshold_value: number;
      window_days: number | null;
    }[]
  ) {
    for (const item of settings) {
      if (item.alert_type === "CHANGE_PCT") {
        family.CHANGE_PCT.is_enabled = item.is_enabled;
        family.CHANGE_PCT.threshold_value = item.threshold_value;
      }
      if (item.alert_type === "DRAWDOWN") {
        family.DRAWDOWN.is_enabled = item.is_enabled;
        family.DRAWDOWN.threshold_value = item.threshold_value;
        family.DRAWDOWN.window_days = item.window_days ?? 60;
      }
    }
  }

  async function load(): Promise<void> {
    loading.value = true;
    failed.value = false;
    try {
      const { data } = await getAlertOverview();
      rows.value = data.items;
      quota.value = data.quota ?? null;
      fillFamilyFrom(data.settings);
    } catch {
      failed.value = true;
    } finally {
      loading.value = false;
    }
  }

  async function saveFamilyDefaults(): Promise<boolean> {
    saving.value = true;
    try {
      await updateAlertSettings([
        {
          alert_type: "CHANGE_PCT" as WatchlistMagnitudeType,
          is_enabled: family.CHANGE_PCT.is_enabled,
          threshold_value: family.CHANGE_PCT.threshold_value,
          window_days: null
        },
        {
          alert_type: "DRAWDOWN" as WatchlistMagnitudeType,
          is_enabled: family.DRAWDOWN.is_enabled,
          threshold_value: family.DRAWDOWN.threshold_value,
          window_days: family.DRAWDOWN.window_days
        }
      ]);
      await load();
      return true;
    } catch {
      return false;
    } finally {
      saving.value = false;
    }
  }

  async function saveItemRule(
    itemId: number,
    alertType: WatchlistAlertType,
    threshold: number,
    isActive: boolean
  ): Promise<boolean> {
    saving.value = true;
    try {
      await upsertItemAlert(itemId, {
        alert_type: alertType,
        threshold_value: threshold,
        is_active: isActive
      });
      return true;
    } catch {
      return false;
    } finally {
      saving.value = false;
    }
  }

  /**
   * 只改启停（`PATCH`）：已存在的规则关掉时走这条，**不清 `last_triggered_at`**。
   * 若走 upsert，到价线的「已触发过」记录会被抹掉（与抽屉区块 `savePrice` 同一口径）。
   */
  async function setRuleActive(
    alertId: number,
    isActive: boolean
  ): Promise<boolean> {
    saving.value = true;
    try {
      await patchAlert(alertId, { is_active: isActive });
      return true;
    } catch {
      return false;
    } finally {
      saving.value = false;
    }
  }

  /**
   * 添加预警第 1 步：把**还没在自选里**的标的加进自选（规则挂在自选行上，
   * 没有自选行就没有 `item_id` 可挂）。已存在的跳过。
   *
   * 三轮改成**批量**（源 CNB #1684 多选）：此前逐只 `createWatchlistItem` + 逐只
   * `load()`，选 10 只要拉 10 次一览（每次都是全量 overview）。现在建完统一拉一次。
   * 返回值是**失败的 symbol 列表**（空数组 = 全部到位），供界面报「N 只失败」。
   */
  async function ensureWatchlistItems(
    targets: Array<{
      symbol: string;
      name?: string;
      asset_type?: string;
      market?: string;
      venue?: string;
    }>
  ): Promise<string[]> {
    const known = new Set(rows.value.map(r => r.item.symbol));
    const missing = targets.filter(t => !known.has(t.symbol));
    if (!missing.length) return [];
    saving.value = true;
    const failed: string[] = [];
    try {
      for (const payload of missing) {
        try {
          await createWatchlistItem(payload);
        } catch {
          failed.push(payload.symbol);
        }
      }
      await load();
      return failed;
    } finally {
      saving.value = false;
    }
  }

  return {
    rows,
    family,
    loading,
    saving,
    failed,
    listFilter,
    expanded,
    quota,
    configuredCount,
    visibleRows,
    alertlessRows,
    load,
    saveFamilyDefaults,
    saveItemRule,
    setRuleActive,
    ensureWatchlistItems
  };
}
