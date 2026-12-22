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
  upsertAlert,
  type WatchlistAlertEffective,
  type WatchlistAlertHistoryItem,
  type WatchlistAlertOverviewRow,
  type WatchlistAlertQuota,
  type WatchlistAlertType,
  type WatchlistMagnitudeType
} from "@/api/watchlistAlerts";
import { targetKey } from "./useAlertTargetPicker";
import {
  filterAlertRows,
  isConfiguredRow,
  supportsAlert,
  presetTemplateOf,
  type AlertListFilter,
  type AlertPresetCategory,
  type AlertPresetRule
} from "../alertCenterModel";

/** 提醒配额超限的业务错误码（后端 `quota.ALERT_QUOTA_EXCEEDED_CODE`） */
const ALERT_QUOTA_EXCEEDED_CODE = 3006;

/** 家庭默认草稿（与 `AlertFamilyCard` 的 `AlertFamilyDraft` 同形状） */
export interface FamilyDraft {
  CHANGE_PCT: { is_enabled: boolean; threshold_value: number };
  CHANGE_UP: { is_enabled: boolean; threshold_value: number };
  DRAWDOWN: {
    is_enabled: boolean;
    threshold_value: number;
    window_days: number;
  };
}

function cloneFamily(src: FamilyDraft): FamilyDraft {
  return JSON.parse(JSON.stringify(src)) as FamilyDraft;
}

export interface PresetApplyResult {
  appliedItems: number;
  failedItems: number;
  quotaHit: boolean;
  /** 因「该标的该类型已有规则」而跳过的条数（只补空缺、不覆盖用户自设规则） */
  skippedRules: number;
}

export function useAlertCenter() {
  const rows = ref<WatchlistAlertOverviewRow[]>([]);
  const loading = ref(false);
  const saving = ref(false);
  const failed = ref(false);
  /** 列表筛选：**默认只看已设提醒**（用户 2026-12-19：「只显示已配置预警项」） */
  const listFilter = ref<AlertListFilter>("configured");
  /** 已展开的标的 key 集合（`item.key`；#3854 起行身份不再保证有数字 id） */
  const expanded = ref<string[]>([]);
  /** 条数配额（免费 10 条 / 付费不限），后端随 overview 下发 */
  const quota = ref<WatchlistAlertQuota | null>(null);
  /** 最近触发记录（`GET /api/watchlist/alerts/history/`） */
  const history = ref<WatchlistAlertHistoryItem[]>([]);
  const historyLoading = ref(false);
  const historyFailed = ref(false);

  /** 家庭默认草稿（三个幅度类；到价 / 持有收益率是逐标的，不在默认里） */
  const family = reactive<FamilyDraft>({
    CHANGE_PCT: { is_enabled: false, threshold_value: 5 },
    CHANGE_UP: { is_enabled: false, threshold_value: 5 },
    DRAWDOWN: { is_enabled: false, threshold_value: 10, window_days: 60 }
  });
  /** 上次已保存（或刚载入）的快照：草稿与它不一致 = 有未保存修改 */
  const familySaved = ref<FamilyDraft>(cloneFamily(family));

  const familyDirty = computed(
    () => JSON.stringify(family) !== JSON.stringify(familySaved.value)
  );

  /** 记下快照（保存成功后 / 载入后调用；不在这里改草稿） */
  function markFamilySaved(): void {
    familySaved.value = cloneFamily(family);
  }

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
      markFamilySaved();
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
      // load() 会把草稿重新按服务端值填一遍并刷新快照 ⇒ familyDirty 归零
      await load();
      return true;
    } catch {
      return false;
    } finally {
      saving.value = false;
    }
  }

  /**
   * 按业务键保存单标的规则（#3854）：行身份是 `item`（symbol/market/venue/asset_type），
   * 不再需要「先有自选行拿 item_id」。
   */
  async function saveRule(
    item: {
      symbol: string;
      market?: string;
      venue?: string;
      asset_type?: string | null;
    },
    alertType: WatchlistAlertType,
    threshold: number,
    isActive: boolean,
    stepPct?: number | null
  ): Promise<boolean> {
    saving.value = true;
    try {
      await upsertAlert({
        symbol: item.symbol,
        market: item.market,
        venue: item.venue,
        asset_type: item.asset_type ?? undefined,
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

  /**
   * 套用预设模板（源 CNB #1877：**只补空缺、不覆盖**）。
   *
   * `upsertAlert` 是覆盖式写入（会改掉用户自己设的阈值、还清 `last_triggered_at`），
   * 故这里先在本地判一次：该标的该类型**已有规则**（含停用 / 已触发）就跳过，
   * 只给缺的那些类型建规则。用户那句「自定义规则不该被模板覆盖」照此落地。
   */
  async function applyPreset(
    keys: string[],
    presetRules: AlertPresetRule[],
    category: AlertPresetCategory
  ): Promise<PresetApplyResult> {
    const result: PresetApplyResult = {
      appliedItems: 0,
      failedItems: 0,
      quotaHit: false,
      skippedRules: 0
    };
    if (!keys.length) return result;
    const byKey = new Map(rows.value.map(row => [row.item.key, row]));
    saving.value = true;
    try {
      for (const key of keys) {
        const row = byKey.get(key);
        if (!row) {
          result.failedItems += 1;
          continue;
        }
        let itemOk = true;
        let wrote = 0;
        for (const rule of presetRules) {
          // 只补空缺：已有同类规则（含停用 / 已触发）一律跳过，不覆盖用户自设的阈值
          if (row.rules.some(r => r.alert_type === rule.alertType)) {
            result.skippedRules += 1;
            continue;
          }
          try {
            await upsertAlert({
              symbol: row.item.symbol,
              market: row.item.market,
              venue: row.item.venue ?? undefined,
              asset_type: row.item.asset_type ?? undefined,
              alert_type: rule.alertType,
              threshold_value: rule.threshold,
              is_active: true
            });
            wrote += 1;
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
        // 一条也没写（全被跳过）的标的不算「已套用」——否则消息会说「已为 N 只套用」
        if (itemOk && wrote > 0) result.appliedItems += 1;
        else if (!itemOk) result.failedItems += 1;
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
      } else if (result.appliedItems === 0 && result.skippedRules > 0) {
        ElMessage.info(
          `所选标的的同类规则都已存在，已跳过 ${result.skippedRules} 条（不覆盖你设过的阈值）`
        );
      } else if (result.skippedRules > 0) {
        ElMessage.success(
          `已为 ${result.appliedItems} 只标的套用「${label}」模板（跳过 ${result.skippedRules} 条你已设过的规则）`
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
   * 给「一览里还没有行」的选中项造一条**合成行**（源 CNB #1877 P1-2 剩余那一半）。
   *
   * 提醒与自选已解耦（#3854 写路径 / #1879 读路径）：全市场里选一只既不在自选、
   * 也没有持仓的标的，规则照样建得进去，而且 `collect_targets` 会把它作为
   * `source='alert'` 的行带回来（配了就会响）。所以页面**不该再拦**「请先加入自选」。
   *
   * 合成行只用于「打开抽屉设阈值」这一步：`effective` 按家庭默认口径填（幅度类来自
   * 家庭默认、到价 / 持有收益率默认关），`quote` 全 null（没有行情就不显示距离，
   * 不拿 0 兜底），保存后 `load()` 会用后端真实行把它换掉。
   */
  function syntheticRow(target: {
    key: string;
    symbol: string;
    name?: string | null;
    market?: string | null;
    venue?: string | null;
    asset_type?: string | null;
  }): WatchlistAlertOverviewRow {
    const assetType = target.asset_type ?? null;
    const fromFamily = (draft: {
      is_enabled: boolean;
      threshold_value: number;
    }): WatchlistAlertEffective => ({
      is_enabled: draft.is_enabled,
      threshold_value: draft.threshold_value,
      window_days: null,
      source: draft.is_enabled ? "family" : "off"
    });
    return {
      item: {
        id: null,
        key: target.key,
        symbol: target.symbol,
        name: target.name ?? "",
        market: target.market ?? "",
        asset_type: assetType,
        venue: target.venue ?? "",
        source: "alert"
      },
      rules: [],
      effective: {
        CHANGE_PCT: fromFamily(family.CHANGE_PCT),
        CHANGE_UP: fromFamily(family.CHANGE_UP),
        DRAWDOWN: {
          ...fromFamily(family.DRAWDOWN),
          window_days: family.DRAWDOWN.window_days
        }
      },
      quote: { latest: null, prev: null, window_high: null, as_of: null },
      holding: {
        has_holding: false,
        quantity: null,
        cost_price: null,
        return_pct: null
      },
      has_quote: supportsAlert(assetType)
    };
  }

  /**
   * 「添加预警」第 1 步之后：把所有选中行展开（第二步逐只设阈值的入口）。
   *
   * #3854 起不再「先加入自选」——规则按业务键建，选中项要么已在标的池里
   * （自选或持仓），要么由用户在下一步直接建规则。这里只负责展开已存在的行。
   */
  function expandTargets(
    targets: Array<{
      key?: string;
      symbol: string;
      name?: string | null;
      market?: string | null;
      venue?: string | null;
      asset_type?: string | null;
    }>
  ): number {
    const keys: string[] = [];
    for (const target of targets) {
      const hit = rows.value.find(
        r =>
          r.item.symbol === target.symbol &&
          (!target.market || r.item.market === target.market) &&
          (target.venue == null || (r.item.venue ?? "") === target.venue)
      );
      if (hit) {
        keys.push(hit.item.key);
        continue;
      }
      // 池外标的（既不在自选也不在持仓）：提醒与自选是两件事，照样能设 ——
      // 造一条合成行塞进列表，抽屉与保存走同一条路（保存按业务键建规则）。
      if (!supportsAlert(target.asset_type)) continue;
      const key = target.key ?? targetKey(target);
      if (!rows.value.some(r => r.item.key === key)) {
        rows.value = [...rows.value, syntheticRow({ ...target, key })];
      }
      keys.push(key);
    }
    for (const key of keys) {
      if (!expanded.value.includes(key)) expanded.value.push(key);
    }
    if (keys.length) listFilter.value = "configured";
    return keys.length;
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
    familyDirty,
    visibleRows,
    alertlessRows,
    load,
    loadHistory,
    saveFamilyDefaults,
    saveRule,
    setRuleActive,
    removeRule,
    applyPreset,
    expandTargets
  };
}
