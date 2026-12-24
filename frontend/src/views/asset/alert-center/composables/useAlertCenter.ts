/**
 * 提醒中心取数与页面状态（源 CNB #1684）。
 *
 * 四件事分开：① 拉一览（只读，不触发扫描）② 改家庭默认 ③ 改单标的规则
 * ④ 添加预警（池外标的也能直接设规则；一览里没有行时造合成行进抽屉）。
 * 写动作成功后**重拉一次**（家庭默认改了会影响所有「沿用默认」的标的，前端不复算）。
 */
import { computed, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  applyAlertBatch,
  applyPresetBatch,
  getAlertEvents,
  getAlertHistory,
  getAlertOverview,
  updateAlertEvents,
  updateAlertSettings,
  type AlertBatchOperation,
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
  isFamilyAlertType,
  ruleBatchDeleteConfirmMessage,
  ruleDeleteConfirmMessage,
  ruleDeleteConfirmTitle,
  supportsAlert,
  presetTemplateOf,
  type AlertListFilter,
  type AlertPresetCategory,
  type AlertPresetRule,
  type AlertRuleDraft
} from "../alertCenterModel";
import { saveAlertDrafts, type AlertSaveResult } from "../alertRuleSave";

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
  /**
   * 事件提醒（#3982 基金经理变更）：没有阈值、没有窗口。
   *
   * `available` 是「这个家庭的**事件口径取到了没有**」，不是业务字段：
   * 取不到时既不渲染开关、也不在保存时发请求——否则「本来开着、这次只是改阈值」
   * 会被草稿里的默认 false 悄悄关掉（用户没动过的东西被改了是最难查的一类 bug）。
   * `label` 由后端下发，前端不存第二份文案来源。
   */
  MANAGER_CHANGE: { is_enabled: boolean; available: boolean; label: string };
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
  /**
   * 抽屉里的「待设队列」（`item.key` 列表）：
   * ① 点某一行「设置」→ 队列只有那一只；②「添加预警」多选确认后 → 队列是选中的那几只；
   * 抽屉头上显示「第 2 / 3 只」并可「下一只」，逐只设完不用回列表翻。
   * #3854 起行身份不再保证有数字 id，一律用 `item.key`。
   */
  const editQueue = ref<string[]>([]);
  const editIndex = ref(0);
  const editorVisible = ref(false);
  /** 条数配额（免费 10 条 / 付费不限），后端随 overview 下发 */
  const quota = ref<WatchlistAlertQuota | null>(null);
  /** 最近触发记录（`GET /api/watchlist/alerts/history/`） */
  const history = ref<WatchlistAlertHistoryItem[]>([]);
  const historyLoading = ref(false);
  const historyFailed = ref(false);

  /** 家庭默认草稿（三个幅度类 + 一个事件类；到价 / 持有收益率是逐标的，不在默认里） */
  const family = reactive<FamilyDraft>({
    CHANGE_PCT: { is_enabled: false, threshold_value: 5 },
    CHANGE_UP: { is_enabled: false, threshold_value: 5 },
    DRAWDOWN: { is_enabled: false, threshold_value: 10, window_days: 60 },
    MANAGER_CHANGE: {
      is_enabled: false,
      available: false,
      label: "基金经理变更"
    }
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

  /** 事件类默认口径（#3982）：`available` 只在**取到了**才为真，见 `FamilyDraft` 注释 */
  function fillEventsFrom(
    items: { event_type: string; is_enabled: boolean; label?: string }[]
  ) {
    const item = items.find(i => i.event_type === "MANAGER_CHANGE");
    family.MANAGER_CHANGE.label = item?.label || "基金经理变更";
    family.MANAGER_CHANGE.is_enabled = !!item?.is_enabled;
    family.MANAGER_CHANGE.available = !!item;
  }

  async function load(): Promise<void> {
    loading.value = true;
    failed.value = false;
    try {
      // 两个端点并行：事件口径取不到不该让整页失败（幅度类提醒仍然可用），
      // 故它的错误在局部吞掉，`available=false` 让卡片不渲染那一行。
      const [overview, events] = await Promise.all([
        getAlertOverview(),
        getAlertEvents().catch(() => null)
      ]);
      const { data } = overview;
      rows.value = data.items;
      quota.value = data.quota ?? null;
      fillFamilyFrom(data.settings);
      if (events) fillEventsFrom(events.data.items);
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
      // 事件类口径是另一张表 / 另一条端点：只在**取到了**才写，避免「本来开着、
      // 这次只改阈值」被草稿里的默认 false 悄悄关掉（见 FamilyDraft 的 available）。
      if (family.MANAGER_CHANGE.available) {
        await updateAlertEvents([
          {
            event_type: "MANAGER_CHANGE",
            is_enabled: family.MANAGER_CHANGE.is_enabled
          }
        ]);
      }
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
   * 一次提交整批规则操作（`POST /api/alerts/batch/`，一个事务）。
   *
   * 单条的启停 / 删除与整卡的「全部停用 / 全部启用 / 全部删除」全走这一条——
   * 逐条发请求时 N 条规则就是 N 次往返，且中途失败会留下半批写入。
   */
  async function runBatch(operations: AlertBatchOperation[]): Promise<boolean> {
    if (!operations.length) return true;
    saving.value = true;
    try {
      await applyAlertBatch(operations);
      return true;
    } catch {
      return false;
    } finally {
      saving.value = false;
    }
  }

  /**
   * 启停一批规则（单条切换与整卡「全部停用 / 全部启用」共用）。
   *
   * 先乐观改本地 `rows` 的 `is_active`（列表立刻变成目标态），再后台批量 patch；
   * 无论成败都重拉一次 overview——成功时用它校正（生效口径 / 配额可能是服务端算的），
   * 失败时它就是回滚（本地那次乐观改动被服务端真相覆盖掉）。
   */
  async function toggleRules(
    ids: number[],
    isActive: boolean
  ): Promise<boolean> {
    if (!ids.length) return false;
    const idSet = new Set(ids);
    for (const row of rows.value) {
      for (const rule of row.rules) {
        if (idSet.has(rule.id)) rule.is_active = isActive;
      }
    }
    const ok = await runBatch(
      ids.map(id => ({ op: "patch" as const, id, is_active: isActive }))
    );
    if (!ok) ElMessage.error("操作失败，请稍后重试");
    await load();
    return ok;
  }

  /** 家庭默认的**已保存**口径：确认文案描述的是服务端状态，所以取快照而不是草稿 */
  function savedFamilySetting(
    alertType: WatchlistAlertType
  ): { is_enabled: boolean; threshold_value: number } | null {
    if (alertType === "CHANGE_PCT") return familySaved.value.CHANGE_PCT;
    if (alertType === "CHANGE_UP") return familySaved.value.CHANGE_UP;
    if (alertType === "DRAWDOWN") return familySaved.value.DRAWDOWN;
    return null;
  }

  /**
   * 删除单条规则。二次确认先把后果说清（幅度类删完可能回落到家庭默认），
   * 确认后走批量 `delete` + 重拉一览；返回是否真的删了。
   */
  async function removeRule(payload: {
    ruleId: number;
    alertType: WatchlistAlertType;
    threshold: number;
  }): Promise<boolean> {
    const row = rows.value.find(r =>
      r.rules.some(rule => rule.id === payload.ruleId)
    );
    const familySetting = isFamilyAlertType(payload.alertType)
      ? savedFamilySetting(payload.alertType)
      : null;
    try {
      await ElMessageBox.confirm(
        ruleDeleteConfirmMessage(payload.alertType, {
          threshold: payload.threshold,
          assetType: (row?.item.asset_type ?? "").toLowerCase(),
          familyEnabled: familySetting?.is_enabled === true,
          familyThreshold: familySetting?.threshold_value ?? null
        }),
        ruleDeleteConfirmTitle(payload.alertType),
        {
          type: "warning",
          confirmButtonText: "删除",
          cancelButtonText: "取消"
        }
      );
    } catch {
      return false;
    }
    const ok = await runBatch([{ op: "delete", id: payload.ruleId }]);
    if (!ok) {
      ElMessage.error("操作失败，请稍后重试");
      return false;
    }
    await load();
    ElMessage.success("提醒已删除");
    return true;
  }

  /** 整卡删除：该标的的自有规则一次 delete 批处理（确认文案带条数） */
  async function removeProductRules(
    row: WatchlistAlertOverviewRow
  ): Promise<boolean> {
    const ids = row.rules.map(rule => rule.id);
    if (!ids.length) return false;
    try {
      await ElMessageBox.confirm(
        ruleBatchDeleteConfirmMessage(ids.length),
        "全部删除提醒",
        {
          type: "warning",
          confirmButtonText: "全部删除",
          cancelButtonText: "取消"
        }
      );
    } catch {
      return false;
    }
    const ok = await runBatch(ids.map(id => ({ op: "delete" as const, id })));
    if (!ok) {
      ElMessage.error("操作失败，请稍后重试");
      return false;
    }
    await load();
    ElMessage.success(`已删除 ${ids.length} 条提醒`);
    return true;
  }

  /**
   * 保存单只标的的规则草稿（#1884 从页面搬进 composable，页面规模门禁 400 行）。
   *
   * 分流口径（关掉已存在的走 PATCH、幅度类只在压住家庭默认时才落停用行）**只有一份实现**：
   * `alertRuleSave.saveAlertDrafts`——本函数只注入「一次提交整批」的通道，
   * 产品详情页的快捷入口（#3934）用的是同一份。写成功才重拉一览，返回结果给页面做提示与队列推进。
   */
  async function saveDrafts(
    row: WatchlistAlertOverviewRow,
    drafts: AlertRuleDraft[]
  ): Promise<AlertSaveResult> {
    const result = await saveAlertDrafts({
      item: row.item,
      rules: row.rules,
      drafts,
      effective: row.effective,
      transport: { batch: operations => runBatch(operations) }
    });
    if (result.ok) await load();
    return result;
  }

  /**
   * 套用预设模板（源 CNB #1877 P2：**批量端点 + 一次事务 + 只补空缺**）。
   *
   * 此前是 `for 标的 × for 规则 await upsertAlert` 串行发请求（选 50 只 = 150 次往返），
   * 弹窗只能一直转圈（用户原话「为什么这么慢？必须在这个页面上一直等着吗」）。
   * 现走后端 `POST /api/alerts/preset-apply/`：配额一次性校验（超限整批回滚）、
   * 事务一次写完；**先就地更新列表**（乐观：列表立刻变成功态），再后台重拉 overview
   * 校正数字——重拉失败不回滚已成功的写入（那只是数字旧一点）。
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
    const picked = keys
      .map(key => byKey.get(key))
      .filter((row): row is WatchlistAlertOverviewRow => !!row);
    saving.value = true;
    try {
      const { data } = await applyPresetBatch({
        targets: picked.map(row => ({
          symbol: row.item.symbol,
          market: row.item.market,
          venue: row.item.venue ?? undefined,
          asset_type: row.item.asset_type ?? undefined
        })),
        // 模板阈值是只读的（上一轮已砍掉弹窗里的假输入框）
        rules: presetRules.map(rule => ({
          alert_type: rule.alertType,
          threshold_value: rule.threshold
        }))
      });
      result.appliedItems = data?.applied_items ?? 0;
      result.skippedRules = data?.skipped ?? 0;

      // 乐观：给「本次真的要新增」的行就地补上模板规则（列表立刻是成功态），
      // 随后重拉 overview 校正（含配额数字）。重拉失败不改已成功的写入。
      applyOptimistic(picked, presetRules);
      void load().catch(() => {
        console.debug("[alert-center] 套用模板后重拉 overview 失败");
      });

      const label = presetTemplateOf(category).label;
      const unsupported = data?.skipped_unsupported ?? 0;
      if (result.appliedItems === 0 && result.skippedRules > 0) {
        ElMessage.info(
          `所选标的的同类规则都已存在，已跳过 ${result.skippedRules} 条（不覆盖你设过的阈值）`
        );
      } else if (result.skippedRules > 0 || unsupported > 0) {
        const extra = [
          result.skippedRules > 0
            ? `跳过 ${result.skippedRules} 条你已设过的`
            : "",
          unsupported > 0 ? `${unsupported} 条因该品类无行情跳过` : ""
        ]
          .filter(Boolean)
          .join("，");
        ElMessage.success(
          `已为 ${result.appliedItems} 只标的套用「${label}」模板（${extra}）`
        );
      } else {
        ElMessage.success(
          `已为 ${result.appliedItems} 只标的套用「${label}」模板`
        );
      }
      return result;
    } catch (err) {
      const e = err as {
        response?: { status?: number; data?: { error_code?: number } };
      };
      if (
        e?.response?.status === 429 ||
        e?.response?.data?.error_code === ALERT_QUOTA_EXCEEDED_CODE
      ) {
        // 整批回滚：一条也没写（半批写入补不回来，用户没法重试）
        result.quotaHit = true;
        ElMessage.warning("已达免费提醒条数上限，本次未写入任何规则");
      } else {
        result.failedItems = picked.length;
        ElMessage.error("套用失败，请稍后重试");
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
   * 乐观更新：把模板规则就地补进选中行（只补「该类型还没有规则」的那些，与后端同口径）。
   *
   * 不改 `result`、不碰配额数字——那些以后端重拉为准；这里只是让列表别停在旧样子。
   */
  function applyOptimistic(
    picked: WatchlistAlertOverviewRow[],
    presetRules: AlertPresetRule[]
  ): void {
    for (const row of picked) {
      const missing = presetRules.filter(
        rule => !row.rules.some(r => r.alert_type === rule.alertType)
      );
      if (!missing.length) continue;
      row.rules = [
        ...row.rules,
        ...missing.map((rule, index) => ({
          id: -(index + 1),
          item_id: row.item.id,
          alert_type: rule.alertType,
          threshold_value: rule.threshold,
          is_active: true,
          last_triggered_at: null,
          symbol: row.item.symbol,
          market: row.item.market,
          venue: row.item.venue ?? "",
          asset_type: row.item.asset_type ?? ""
        }))
      ];
    }
  }

  /**
   * 打开单只标的的规则抽屉（2026-12-22，源 CNB #1877：内联展开改抽屉）。
   * 传 key 只是为了让「设置」按钮的事件不带参数——调用方传 `row.item.key`。
   */
  function openEditor(key: string): void {
    editQueue.value = [key];
    editIndex.value = 0;
    editorVisible.value = true;
  }

  /** 队列里的下一只（抽屉 footer 的「下一只」） */
  function nextInQueue(): void {
    if (editIndex.value + 1 < editQueue.value.length) editIndex.value += 1;
  }

  /** 抽屉当前在设的那一行（队列空 / key 已失效 ⇒ null，抽屉不渲染表单） */
  const editorRow = computed(
    () =>
      rows.value.find(r => r.item.key === editQueue.value[editIndex.value]) ??
      null
  );

  /**
   * 「添加预警」第 1 步之后：把选中项排成**待设队列**并打开抽屉（第二步逐只设阈值）。
   *
   * 提醒与自选已解耦（#3854 / 源 CNB #1877）：池外标的（既不在自选也没有持仓）
   * 不再拦「请先加入自选」——没有行时造一条合成行（`syntheticRow`）进队列，
   * 保存后 `load()` 用后端真实行替换；无行情品类（经理 / 投顾组合 / 指数）跳过。
   */
  function queueEdit(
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
    if (keys.length) {
      editQueue.value = keys;
      editIndex.value = 0;
      editorVisible.value = true;
      listFilter.value = "configured";
    }
    return keys.length;
  }

  return {
    rows,
    family,
    loading,
    saving,
    failed,
    listFilter,
    editQueue,
    editIndex,
    editorVisible,
    editorRow,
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
    saveDrafts,
    toggleRules,
    removeRule,
    removeProductRules,
    applyPreset,
    openEditor,
    nextInQueue,
    queueEdit
  };
}
