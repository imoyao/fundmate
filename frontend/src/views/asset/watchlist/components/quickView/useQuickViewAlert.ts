import { computed, reactive, ref, watch, type Ref } from "vue";
import { ElMessage } from "element-plus";
import type { WatchlistItem } from "@/api/watchlist";
import {
  getItemAlerts,
  patchAlert,
  upsertItemAlert,
  type WatchlistAlertEffective,
  type WatchlistAlertType,
  type WatchlistItemAlerts
} from "@/api/watchlistAlerts";
import { pricePrecision } from "@/utils/pricePrecision";

/**
 * 自选速览抽屉「提醒」区块的取数、校验与保存逻辑。
 *
 * 从 `QuickViewAlertSection.vue` 抽出，理由不是复用（只有一处调用），而是
 * 组件模板 + 样式已把 .vue 顶过 400 行规模门禁；这里只搬家，不重写口径：
 * 规则层级、家庭默认覆盖、阈值校验与成功文案全部沿用原实现。
 */
export function useQuickViewAlert(
  item: Ref<WatchlistItem | null>,
  /**
   * 是否在抽屉打开时**自动展开**提醒表单（操作列「设置提醒」入口用）。
   * 默认收起是既有常态；只有从该入口进去的那一次直接展开，其余入口行为不变。
   */
  autoExpand?: () => boolean
) {
  const loading = ref(false);
  const saving = ref(false);
  const detail = ref<WatchlistItemAlerts | null>(null);

  /** 默认收起：折叠态只给生效口径摘要，点「调整」才展开输入控件 */
  const expanded = ref(false);

  const form = reactive({
    priceUp: { enabled: false, value: 0 },
    priceDown: { enabled: false, value: 0 },
    pct: { enabled: false, value: 5 },
    drawdown: { enabled: false, value: 10 }
  });

  const precision = computed(() =>
    pricePrecision(item.value?.asset_type ?? "")
  );

  const quote = computed(() => detail.value?.quote ?? null);
  const windowDays = computed(
    () => detail.value?.effective.DRAWDOWN.window_days ?? 60
  );

  const latestText = computed(() => {
    const q = quote.value;
    if (!q || q.latest == null) return "暂无行情";
    const asOf = q.as_of ? `（截至 ${q.as_of}）` : "";
    return `现价 ${q.latest.toFixed(precision.value)}${asOf}`;
  });

  const highText = computed(() => {
    const q = quote.value;
    if (!q || q.window_high == null) return "";
    return `近 ${windowDays.value} 日高点 ${q.window_high.toFixed(precision.value)}`;
  });

  /**
   * 折叠态摘要取「生效口径」而不是表单草稿：用户改了输入框没保存时
   * 摘要不跟着变。幅度类标出来源（自有规则 / 家庭默认）。
   */
  const summaryText = computed(() => {
    const d = detail.value;
    if (!d) return "";
    const parts: string[] = [];
    const activeRule = (type: WatchlistAlertType) =>
      d.rules.find(rule => rule.alert_type === type && rule.is_active);
    const up = activeRule("PRICE_UP");
    if (up) parts.push(`涨到 ${up.threshold_value.toFixed(precision.value)}`);
    const down = activeRule("PRICE_DOWN");
    if (down)
      parts.push(`跌到 ${down.threshold_value.toFixed(precision.value)}`);
    const pct = d.effective.CHANGE_PCT;
    if (pct.is_enabled && pct.threshold_value > 0) {
      parts.push(
        `单日跌 ${pct.threshold_value}%${pct.source === "family" ? "（沿用默认）" : ""}`
      );
    }
    const dd = d.effective.DRAWDOWN;
    if (dd.is_enabled && dd.threshold_value > 0) {
      const windowText = dd.window_days ? `（近 ${dd.window_days} 日）` : "";
      parts.push(
        `回撤 ${dd.threshold_value}%${windowText}${dd.source === "family" ? "（沿用默认）" : ""}`
      );
    }
    if (!parts.length) return "未开启提醒";
    return `已开启 ${parts.length} 项：${parts.join(" · ")}`;
  });

  function toggleExpanded() {
    expanded.value = !expanded.value;
  }

  function fillForm(data: WatchlistItemAlerts) {
    const ruleOf = (type: WatchlistAlertType) =>
      data.rules.find(rule => rule.alert_type === type);
    const up = ruleOf("PRICE_UP");
    const down = ruleOf("PRICE_DOWN");
    const latest = data.quote.latest ?? 0;
    form.priceUp.enabled = !!up?.is_active;
    form.priceUp.value = up?.threshold_value ?? latest;
    form.priceDown.enabled = !!down?.is_active;
    form.priceDown.value = down?.threshold_value ?? latest;
    const pct = data.effective.CHANGE_PCT;
    form.pct.enabled = pct.is_enabled;
    form.pct.value = pct.threshold_value;
    const dd = data.effective.DRAWDOWN;
    form.drawdown.enabled = dd.is_enabled;
    form.drawdown.value = dd.threshold_value;
  }

  async function load(itemId: number) {
    loading.value = true;
    try {
      const { data } = await getItemAlerts(itemId);
      detail.value = data;
      fillForm(data);
    } catch {
      detail.value = null;
    } finally {
      loading.value = false;
    }
  }

  watch(
    () => item.value?.id,
    id => {
      // 「设置提醒」入口进来时直接展开，其余入口保持默认收起
      expanded.value = !!id && !!autoExpand?.();
      if (id) load(id);
    },
    { immediate: true }
  );

  function validate(): boolean {
    if (form.priceUp.enabled && !(form.priceUp.value > 0)) {
      ElMessage.warning("请填写有效的「涨到」价格");
      return false;
    }
    if (form.priceDown.enabled && !(form.priceDown.value > 0)) {
      ElMessage.warning("请填写有效的「跌到」价格");
      return false;
    }
    if (form.pct.enabled && !(form.pct.value > 0 && form.pct.value <= 50)) {
      ElMessage.warning("单日跌幅阈值需在 0.5~50% 之间");
      return false;
    }
    if (
      form.drawdown.enabled &&
      !(form.drawdown.value > 0 && form.drawdown.value < 91)
    ) {
      ElMessage.warning("回撤阈值需在 1~90% 之间");
      return false;
    }
    return true;
  }

  async function savePrice(
    type: WatchlistAlertType,
    state: { enabled: boolean; value: number }
  ) {
    const itemId = item.value?.id;
    if (!itemId) return;
    const existing = detail.value?.rules.find(rule => rule.alert_type === type);
    if (state.enabled) {
      await upsertItemAlert(itemId, {
        alert_type: type,
        threshold_value: state.value,
        is_active: true
      });
    } else if (existing?.is_active) {
      await patchAlert(existing.id, { is_active: false });
    }
  }

  async function saveMagnitude(
    type: "CHANGE_PCT" | "DRAWDOWN",
    state: { enabled: boolean; value: number },
    effective: WatchlistAlertEffective
  ) {
    const itemId = item.value?.id;
    if (!itemId) return;
    const existing = detail.value?.rules.find(rule => rule.alert_type === type);
    if (state.enabled) {
      await upsertItemAlert(itemId, {
        alert_type: type,
        threshold_value: state.value,
        is_active: true
      });
      return;
    }
    if (existing) {
      if (existing.is_active)
        await patchAlert(existing.id, { is_active: false });
      return;
    }
    // 家庭默认开着、本标的要关：落一条停用规则把它盖掉，否则会被默认设置重新点亮
    if (effective.source === "family" && effective.is_enabled) {
      await upsertItemAlert(itemId, {
        alert_type: type,
        threshold_value: effective.threshold_value,
        is_active: false
      });
    }
  }

  async function save() {
    if (!item.value?.id || !detail.value || !validate()) return;
    saving.value = true;
    try {
      await savePrice("PRICE_UP", form.priceUp);
      await savePrice("PRICE_DOWN", form.priceDown);
      await saveMagnitude(
        "CHANGE_PCT",
        form.pct,
        detail.value.effective.CHANGE_PCT
      );
      await saveMagnitude(
        "DRAWDOWN",
        form.drawdown,
        detail.value.effective.DRAWDOWN
      );
      ElMessage.success("提醒已保存");
      await load(item.value.id);
      expanded.value = false;
    } catch {
      ElMessage.error("保存失败，请稍后重试");
    } finally {
      saving.value = false;
    }
  }

  function onSettingsSaved() {
    if (item.value?.id) load(item.value.id);
  }

  return {
    loading,
    saving,
    detail,
    expanded,
    form,
    precision,
    windowDays,
    latestText,
    highText,
    summaryText,
    toggleExpanded,
    load,
    save,
    onSettingsSaved
  };
}
