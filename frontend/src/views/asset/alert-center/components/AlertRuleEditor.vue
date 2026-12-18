<!--
  单只标的的四类规则编辑器（源 CNB #1684）。
  只负责表单、校验与「距现价多远」的即时提示；写库交给外层（`save` 事件）——
  一只标的一条写路径，写完全页重拉一次。
-->
<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import { ElMessage } from "element-plus";
import { formatPrice, priceInputMeta } from "@/utils/pricePrecision";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import { distanceOf, type AlertRuleDraft } from "../alertCenterModel";

defineOptions({ name: "AlertRuleEditor" });

const props = defineProps<{
  row: WatchlistAlertOverviewRow;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "save", payload: AlertRuleDraft[]): void;
}>();

const assetType = computed(() =>
  (props.row.item.asset_type ?? "").toLowerCase()
);
const priceMeta = computed(() => priceInputMeta(assetType.value));
const windowDays = computed(
  () => props.row.effective.DRAWDOWN.window_days ?? 60
);

const form = reactive({
  priceUp: { enabled: false, value: 0 },
  priceDown: { enabled: false, value: 0 },
  pct: { enabled: false, value: 5 },
  drawdown: { enabled: false, value: 10 }
});

function ruleOf(type: WatchlistAlertType) {
  return props.row.rules.find(r => r.alert_type === type) ?? null;
}

function fillFromRow() {
  const up = ruleOf("PRICE_UP");
  const down = ruleOf("PRICE_DOWN");
  const latest = props.row.quote.latest ?? 0;
  form.priceUp.enabled = !!up && up.is_active !== false;
  form.priceUp.value = up ? up.threshold_value : latest;
  form.priceDown.enabled = !!down && down.is_active !== false;
  form.priceDown.value = down ? down.threshold_value : latest;

  const pct = props.row.effective.CHANGE_PCT;
  form.pct.enabled = pct.is_enabled;
  form.pct.value = pct.threshold_value;
  const dd = props.row.effective.DRAWDOWN;
  form.drawdown.enabled = dd.is_enabled;
  form.drawdown.value = dd.threshold_value;
}

watch(() => props.row, fillFromRow, { immediate: true, deep: true });

/** 现价缺失时不给距离（不拿 0 兜底），文案由纯函数统一产出 */
const hints = computed(() => ({
  priceUp: form.priceUp.enabled
    ? (distanceOf(
        "PRICE_UP",
        form.priceUp.value,
        props.row.quote,
        assetType.value
      )?.text ?? "")
    : "",
  priceDown: form.priceDown.enabled
    ? (distanceOf(
        "PRICE_DOWN",
        form.priceDown.value,
        props.row.quote,
        assetType.value
      )?.text ?? "")
    : "",
  pct: form.pct.enabled
    ? (distanceOf("CHANGE_PCT", form.pct.value, props.row.quote)?.text ?? "")
    : "",
  drawdown: form.drawdown.enabled
    ? (distanceOf("DRAWDOWN", form.drawdown.value, props.row.quote)?.text ?? "")
    : ""
}));

const latestText = computed(() => {
  const q = props.row.quote;
  if (q.latest == null) return "暂无行情";
  const asOf = q.as_of ? `（截至 ${q.as_of}）` : "";
  return `现价 ${formatPrice(q.latest, assetType.value)}${asOf}`;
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

function save() {
  if (!validate()) return;
  emit("save", [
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
      alertType: "DRAWDOWN",
      threshold: form.drawdown.value,
      isActive: form.drawdown.enabled
    }
  ]);
}
</script>

<template>
  <div class="ae-body">
    <p class="ae-quote">{{ latestText }}</p>

    <div class="ae-row">
      <el-switch v-model="form.priceUp.enabled" size="small" />
      <span class="ae-row__label">涨到</span>
      <el-input-number
        v-model="form.priceUp.value"
        class="ae-row__num"
        size="small"
        :controls="false"
        :precision="priceMeta.precision"
        :step="priceMeta.step"
        :min="0"
        :disabled="!form.priceUp.enabled"
      />
      <span class="ae-row__unit">元</span>
    </div>
    <p v-if="hints.priceUp" class="ae-hint">{{ hints.priceUp }}</p>

    <div class="ae-row">
      <el-switch v-model="form.priceDown.enabled" size="small" />
      <span class="ae-row__label">跌到</span>
      <el-input-number
        v-model="form.priceDown.value"
        class="ae-row__num"
        size="small"
        :controls="false"
        :precision="priceMeta.precision"
        :step="priceMeta.step"
        :min="0"
        :disabled="!form.priceDown.enabled"
      />
      <span class="ae-row__unit">元</span>
    </div>
    <p v-if="hints.priceDown" class="ae-hint">{{ hints.priceDown }}</p>

    <div class="ae-row">
      <el-switch v-model="form.pct.enabled" size="small" />
      <span class="ae-row__label">单日跌幅</span>
      <el-input-number
        v-model="form.pct.value"
        class="ae-row__num"
        size="small"
        :controls="false"
        :precision="2"
        :min="0.5"
        :max="50"
        :disabled="!form.pct.enabled"
      />
      <span class="ae-row__unit">% 以上</span>
    </div>
    <p v-if="hints.pct" class="ae-hint">{{ hints.pct }}</p>

    <div class="ae-row">
      <el-switch v-model="form.drawdown.enabled" size="small" />
      <span class="ae-row__label">自高点回撤</span>
      <el-input-number
        v-model="form.drawdown.value"
        class="ae-row__num"
        size="small"
        :controls="false"
        :precision="2"
        :min="1"
        :max="90"
        :disabled="!form.drawdown.enabled"
      />
      <span class="ae-row__unit">% 以上（近 {{ windowDays }} 日）</span>
    </div>
    <p v-if="hints.drawdown" class="ae-hint">{{ hints.drawdown }}</p>

    <div class="ae-foot">
      <el-button size="small" type="primary" :loading="saving" @click="save">
        保存提醒
      </el-button>
      <span class="ae-hint ae-hint--foot">
        到价提醒触发一次后自动关闭；跌幅同一天、回撤同一周各只提醒一次。
      </span>
    </div>
  </div>
</template>

<style scoped lang="scss">
.ae-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.ae-quote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.ae-row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.ae-row__label {
  min-width: 84px;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.ae-row__num {
  width: 108px;
}

.ae-row__unit {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.ae-hint {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.ae-hint--foot {
  margin: 0;
}

.ae-foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
}
</style>
