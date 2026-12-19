/**
 * 提醒中心取数与页面状态（源 CNB #1684）。
 *
 * 四件事分开：① 拉一览（只读，不触发扫描）② 改家庭默认 ③ 改单标的规则
 * ④ 添加预警（选一只不在自选里的标的 → 先入自选再设规则）。
 * 写动作成功后**重拉一次**（家庭默认改了会影响所有「沿用默认」的标的，前端不复算）。
 */
import { computed, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  deleteAlert,
  getAlertHistory,
  getAlertOverview,
  patchAlert,
  updateAlertSettings,
  upsertItemAlert,
  type WatchlistAlertHistoryItem,
  type WatchlistAlertOverviewRow,
  type WatchlistAlertQuota,
  type WatchlistAlertType,
  type WatchlistMagnitudeType
} from "@/api/watchlistAlerts";
import { createWatchlistItem } from "@/api/watchlist";
import {
  filterAlertRows,
  isConfiguredRow,
  presetTemplateOf,
  type AlertListFilter,
  type AlertPresetCategory,
  type AlertPresetRule
} from "../alertCenterModel";

/** 提醒配额超限的业务错误码（后端 `quota.ALERT_QUOTA_EXCEEDED_CODE`） */
const ALERT_QUOTA_EXCEEDED_CODE = 3006;

export interface PresetApplyResult {
  appliedItems: number;
  failedItems: number;
  quotaHit: boolean;
}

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
  /** 最近触发记录（`GET /api/watchlist/alerts/history/`） */
  const history = ref<WatchlistAlertHistoryItem[]>([]);
  const historyLoading = ref(false);
  const historyFailed = ref(false);

  /** 家庭默认草稿（三个幅度类；到价 / 持有收益率是逐标的，不在默认里） */
  const family = reactive({
    CHANGE_PCT: { is_enabled: false, threshold_value: 5 },
    CHANGE_UP: { is_enabled: false, threshold_value: 5 },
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
      if (item.alert_type === "CHANGE_UP") {
        family.CHANGE_UP.is_enabled = item.is_enabled;
        family.CHANGE_UP.threshold_value = item.threshold_value;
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

  async function loadHistory(limit = 20): Promise<void> {
    historyLoading.value = true;
    historyFailed.value = false;
    try {
      const { data } = await getAlertHistory(limit);
      history.value = data.items ?? [];
    } catch {
      historyFailed.value = true;
    } finally {
      historyLoading.value = false;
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
          alert_type: "CHANGE_UP" as WatchlistMagnitudeType,
          is_enabled: family.CHANGE_UP.is_enabled,
          threshold_value: family.CHANGE_UP.threshold_value,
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
    isActive: boolean,
    stepPct?: number | null
  ): Promise<boolean> {
    saving.value = true;
    try {
      await upsertItemAlert(itemId, {
        alert_type: alertType,
        threshold_value: threshold,
        is_active: isActive,
        ...(alertType === "HOLDING_RETURN_UP" ||
        alertType === "HOLDING_RETURN_DOWN"
          ? { step_pct: stepPct ?? null }
          : {})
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
   * 删除单标的规则（或删掉幅度类的停用覆盖行 ⇒ 恢复沿用家庭默认）。
   * 二次确认 + 重拉一览；返回是否真的删了。
   */
  async function removeRule(payload: {
    ruleId: number;
    actionText: string;
  }): Promise<boolean> {
    const { ruleId: alertId, actionText } = payload;
    try {
      await ElMessageBox.confirm(
        actionText === "恢复默认"
          ? "将删除这只标的的单独设置，之后沿用家庭默认口径。"
          : "删除后这条提醒不再生效，历史触发记录保留。",
        actionText === "恢复默认" ? "恢复默认" : "删除提醒",
        {
          type: "warning",
          confirmButtonText: actionText,
          cancelButtonText: "取消"
        }
      );
    } catch {
      return false;
    }
    saving.value = true;
    try {
      await deleteAlert(alertId);
      await load();
      ElMessage.success(
        actionText === "恢复默认" ? "已恢复沿用默认" : "提醒已删除"
      );
      return true;
    } catch {
      ElMessage.error("操作失败，请稍后重试");
      return false;
    } finally {
      saving.value = false;
    }
  }

  /** 套用预设模板：逐只标的逐条 upsert；超配额即停并如实报告 */
  async function applyPreset(
    itemIds: number[],
    presetRules: AlertPresetRule[],
    category: AlertPresetCategory
  ): Promise<PresetApplyResult> {
    const result: PresetApplyResult = {
      appliedItems: 0,
      failedItems: 0,
      quotaHit: false
    };
    if (!itemIds.length) return result;
    saving.value = true;
    try {
      for (const itemId of itemIds) {
        let itemOk = true;
        for (const rule of presetRules) {
          try {
            await upsertItemAlert(itemId, {
              alert_type: rule.alertType,
              threshold_value: rule.threshold,
              is_active: true
            });
          } catch (err) {
            const e = err as {
              response?: { status?: number; data?: { error_code?: number } };
            };
            if (
              e?.response?.status === 429 ||
              e?.response?.data?.error_code === ALERT_QUOTA_EXCEEDED_CODE
            ) {
              result.quotaHit = true;
            }
            itemOk = false;
            break;
          }
        }
        if (itemOk) result.appliedItems += 1;
        else result.failedItems += 1;
        if (result.quotaHit) break;
      }
      await load();
      const label = presetTemplateOf(category).label;
      if (result.quotaHit) {
        ElMessage.warning(
          `已达免费提醒条数上限，已为 ${result.appliedItems} 只标的套用「${label}」模板`
        );
      } else if (result.failedItems > 0) {
        ElMessage.warning(
          `「${label}」模板已套用 ${result.appliedItems} 只，${result.failedItems} 只失败`
        );
      } else {
        ElMessage.success(
          `已为 ${result.appliedItems} 只标的套用「${label}」模板`
        );
      }
      return result;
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
    history,
    historyLoading,
    historyFailed,
    configuredCount,
    visibleRows,
    alertlessRows,
    load,
    loadHistory,
    saveFamilyDefaults,
    saveItemRule,
    setRuleActive,
    removeRule,
    applyPreset,
    ensureWatchlistItems
  };
}
