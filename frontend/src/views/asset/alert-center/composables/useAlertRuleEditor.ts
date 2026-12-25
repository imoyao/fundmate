/**
 * 单只标的提醒编辑器的表单状态、距离提示与校验（2026-12-19 从 AlertRuleEditor.vue 拆出，
 * 页面规模门禁 400 行；同时让新增类型的阈值/步进校验可被纯逻辑复用）。
 */
import { computed, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { formatPrice, priceInputMeta } from "@/utils/pricePrecision";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import { distanceOf, type AlertRuleDraft } from "../alertCenterModel";

/** 打开抽屉时预先带入的一条阈值（详情页快捷标签用） */
export interface AlertRulePrefill {
  alertType: WatchlistAlertType;
  threshold: number;
}

export function useAlertRuleEditor(
  getRow: () => WatchlistAlertOverviewRow,
  getPrefill?: () => AlertRulePrefill | null | undefined
) {
  const assetType = computed(() =>
    (getRow().item.asset_type ?? "").toLowerCase()
  );
  const priceMeta = computed(() => priceInputMeta(assetType.value));
  const windowDays = computed(
    () => getRow().effective.DRAWDOWN.window_days ?? 60
  );
  const holding = computed(() => getRow().holding ?? null);
  const hasHolding = computed(() => !!holding.value?.has_holding);

  const form = reactive({
    priceUp: { enabled: false, value: 0 },
    priceDown: { enabled: false, value: 0 },
    pct: { enabled: false, value: 5 },
    rise: { enabled: false, value: 5 },
    drawdown: { enabled: false, value: 10 },
    holdingUp: { enabled: false, value: 20, step: 10 },
    holdingDown: { enabled: false, value: 10, step: 10 }
  });

  function ruleOf(type: WatchlistAlertType) {
    return getRow().rules.find(r => r.alert_type === type) ?? null;
  }

  /** 表单基线：用来判「有没有改过」，没改过就不该能点保存（改回原值应重新变干净） */
  const baseline = ref<string | null>(null);

  function fillFromRow() {
    const row = getRow();
    const up = ruleOf("PRICE_UP");
    const down = ruleOf("PRICE_DOWN");
    form.priceUp.enabled = !!up && up.is_active !== false;
    // 没有既有规则时**不拿现价当默认阈值**：一开启就等于「现价触发」，下一次扫描立刻响，
    // 而用户并没有真的设过这条线。留空（0 由输入框显示成占位符）逼用户明确填一个数。
    form.priceUp.value = up ? up.threshold_value : 0;
    form.priceDown.enabled = !!down && down.is_active !== false;
    form.priceDown.value = down ? down.threshold_value : 0;

    const pct = row.effective.CHANGE_PCT;
    form.pct.enabled = pct.is_enabled;
    form.pct.value = pct.threshold_value;
    const rise = row.effective.CHANGE_UP;
    form.rise.enabled = rise?.is_enabled ?? false;
    form.rise.value = rise?.threshold_value ?? 5;
    const dd = row.effective.DRAWDOWN;
    form.drawdown.enabled = dd.is_enabled;
    form.drawdown.value = dd.threshold_value;

    const hUp = ruleOf("HOLDING_RETURN_UP");
    form.holdingUp.enabled =
      !!hUp && hUp.is_active !== false && hasHolding.value;
    form.holdingUp.value = hUp ? hUp.threshold_value : 20;
    form.holdingUp.step = hUp?.step_pct ?? 10;
    const hDown = ruleOf("HOLDING_RETURN_DOWN");
    form.holdingDown.enabled =
      !!hDown && hDown.is_active !== false && hasHolding.value;
    form.holdingDown.value = hDown ? hDown.threshold_value : 10;
    form.holdingDown.step = hDown?.step_pct ?? 10;
    baseline.value = JSON.stringify(form);
    applyPrefill();
  }

  /**
   * 把快捷标签带来的阈值填进对应字段并启用。
   *
   * 只在 `baseline` 之后执行：这样预填值与原规则不同就会把表单标成「有改动」，
   * 保存按钮可直接点（否则会落入脏门禁的禁用态）。
   */
  function applyPrefill() {
    const p = getPrefill?.();
    if (!p || !(p.threshold > 0)) return;
    switch (p.alertType) {
      case "PRICE_UP":
        form.priceUp.enabled = true;
        form.priceUp.value = p.threshold;
        break;
      case "PRICE_DOWN":
        form.priceDown.enabled = true;
        form.priceDown.value = p.threshold;
        break;
      case "CHANGE_PCT":
        form.pct.enabled = true;
        form.pct.value = p.threshold;
        break;
      case "CHANGE_UP":
        form.rise.enabled = true;
        form.rise.value = p.threshold;
        break;
      case "DRAWDOWN":
        form.drawdown.enabled = true;
        form.drawdown.value = p.threshold;
        break;
      case "HOLDING_RETURN_UP":
        if (!hasHolding.value) break;
        form.holdingUp.enabled = true;
        form.holdingUp.value = p.threshold;
        break;
      case "HOLDING_RETURN_DOWN":
        if (!hasHolding.value) break;
        form.holdingDown.enabled = true;
        form.holdingDown.value = p.threshold;
        break;
    }
  }

  watch(() => getRow(), fillFromRow, { immediate: true, deep: true });
  watch(
    () => getPrefill?.(),
    next => {
      if (next) fillFromRow();
    },
    { deep: true }
  );

  /** 与基线逐字段比较（JSON 快照）：改回原值也会重新变干净 */
  const dirty = computed(
    () => baseline.value !== null && JSON.stringify(form) !== baseline.value
  );

  /** 现价缺失时不给距离（不拿 0 兜底），文案由纯函数统一产出 */
  const hints = computed(() => {
    const row = getRow();
    return {
      priceUp: form.priceUp.enabled
        ? (distanceOf(
            "PRICE_UP",
            form.priceUp.value,
            row.quote,
            assetType.value
          )?.text ?? "")
        : "",
      priceDown: form.priceDown.enabled
        ? (distanceOf(
            "PRICE_DOWN",
            form.priceDown.value,
            row.quote,
            assetType.value
          )?.text ?? "")
        : "",
      pct: form.pct.enabled
        ? (distanceOf("CHANGE_PCT", form.pct.value, row.quote)?.text ?? "")
        : "",
      rise: form.rise.enabled
        ? (distanceOf("CHANGE_UP", form.rise.value, row.quote)?.text ?? "")
        : "",
      drawdown: form.drawdown.enabled
        ? (distanceOf("DRAWDOWN", form.drawdown.value, row.quote)?.text ?? "")
        : "",
      holdingUp:
        form.holdingUp.enabled && hasHolding.value
          ? (distanceOf(
              "HOLDING_RETURN_UP",
              form.holdingUp.value,
              row.quote,
              assetType.value,
              holding.value
            )?.text ?? "")
          : "",
      holdingDown:
        form.holdingDown.enabled && hasHolding.value
          ? (distanceOf(
              "HOLDING_RETURN_DOWN",
              form.holdingDown.value,
              row.quote,
              assetType.value,
              holding.value
            )?.text ?? "")
          : ""
    };
  });

  const latestText = computed(() => {
    const q = getRow().quote;
    if (q.latest == null) return "暂无行情";
    const asOf = q.as_of ? `（截至 ${q.as_of}）` : "";
    return `现价 ${formatPrice(q.latest, assetType.value)}${asOf}`;
  });

  const holdingText = computed(() => {
    const h = holding.value;
    if (!h?.has_holding) return "暂无持仓，持有收益率提醒不可用";
    const cost =
      h.cost_price != null
        ? `成本 ${formatPrice(h.cost_price, assetType.value)}`
        : "成本未知";
    const ret =
      h.return_pct != null
        ? `当前持有收益率 ${h.return_pct >= 0 ? "+" : ""}${h.return_pct.toFixed(2)}%`
        : "暂无收益率";
    return `持仓 ${h.quantity ?? "—"} · ${cost} · ${ret}`;
  });

  function validate(): boolean {
    if (form.priceUp.enabled && !(form.priceUp.value > 0)) {
      ElMessage.warning("请填写有效的「涨到」价格");
      return false;
    }
    if (form.priceDown.enabled && !(form.priceDown.value > 0)) {
      ElMessage.warning("请填写有效的「跌到」价格");
      return false;
    }
    if (form.pct.enabled && !(form.pct.value >= 0.5 && form.pct.value <= 50)) {
      ElMessage.warning("单日跌幅阈值需在 0.5~50% 之间");
      return false;
    }
    if (
      form.rise.enabled &&
      !(form.rise.value >= 0.5 && form.rise.value <= 50)
    ) {
      ElMessage.warning("单日涨幅阈值需在 0.5~50% 之间");
      return false;
    }
    if (
      form.drawdown.enabled &&
      !(form.drawdown.value >= 1 && form.drawdown.value <= 90)
    ) {
      ElMessage.warning("回撤阈值需在 1~90% 之间");
      return false;
    }
    for (const h of [form.holdingUp, form.holdingDown]) {
      if (!h.enabled || !hasHolding.value) continue;
      if (!(h.value >= 0.5 && h.value <= 500)) {
        ElMessage.warning("持有收益率阈值需在 0.5~500% 之间");
        return false;
      }
      if (!(h.step >= 0.5 && h.step <= 100)) {
        ElMessage.warning("再次提醒步进需在 0.5~100 个百分点之间");
        return false;
      }
    }
    return true;
  }

  /** 校验并组装待保存草稿；校验失败返回 null（已弹提示） */
  function buildDrafts(): AlertRuleDraft[] | null {
    if (!validate()) return null;
    const drafts: AlertRuleDraft[] = [
      {
        alertType: "PRICE_UP",
        threshold: form.priceUp.value,
        isActive: form.priceUp.enabled
      },
      {
        alertType: "PRICE_DOWN",
        threshold: form.priceDown.value,
        isActive: form.priceDown.enabled
      },
      {
        alertType: "CHANGE_PCT",
        threshold: form.pct.value,
        isActive: form.pct.enabled
      },
      {
        alertType: "CHANGE_UP",
        threshold: form.rise.value,
        isActive: form.rise.enabled
      },
      {
        alertType: "DRAWDOWN",
        threshold: form.drawdown.value,
        isActive: form.drawdown.enabled
      }
    ];
    if (hasHolding.value) {
      drafts.push(
        {
          alertType: "HOLDING_RETURN_UP",
          threshold: form.holdingUp.value,
          isActive: form.holdingUp.enabled,
          stepPct: form.holdingUp.step
        },
        {
          alertType: "HOLDING_RETURN_DOWN",
          threshold: form.holdingDown.value,
          isActive: form.holdingDown.enabled,
          stepPct: form.holdingDown.step
        }
      );
    }
    return drafts;
  }

  return {
    form,
    dirty,
    priceMeta,
    windowDays,
    hasHolding,
    hints,
    latestText,
    holdingText,
    buildDrafts
  };
}
