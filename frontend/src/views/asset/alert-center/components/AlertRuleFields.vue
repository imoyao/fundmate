<!--
  提醒规则的**字段呈现层**（源 CNB #1877，P1「共享表单」）。

  同一批阈值此前有**三套表单**（提醒规则页内联 `AlertRuleEditor` /
  自选速览抽屉 `QuickViewAlertSection` / 已删掉的 `AlertSettingsDialog`），字段各有漂移
  （后者只有 CHANGE_PCT + DRAWDOWN，没有 CHANGE_UP；速览抽屉缺单日涨幅）。
  现在字段、标签、步进、禁用条件只在这里写一遍，三处都渲染它。

  本组件**无业务状态**、不取数、不保存：`form` / `hints` / `priceMeta` 全由调用方传进来
  （各自沿用自己已有的 composable：提醒规则页 `useAlertRuleEditor`、速览抽屉
  `useQuickViewAlert`）。字段出现与否也由调用方决定——`form` 里没有的键就不渲染。

  2026-12-22 UI 打磨：到价未设时显示占位符（不再拿现价充数）；字段按用途分组；
  底部机制说明收敛成一枚 `BasisTip` 问号，不常驻两行文字。
-->
<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import AlertRuleDeleteButton from "./AlertRuleDeleteButton.vue";
import type { WatchlistAlertType } from "@/api/watchlistAlerts";

defineOptions({ name: "AlertRuleFields" });

export interface AlertRuleFormShape {
  priceUp: { enabled: boolean; value: number };
  priceDown: { enabled: boolean; value: number };
  pct: { enabled: boolean; value: number };
  rise?: { enabled: boolean; value: number };
  drawdown: { enabled: boolean; value: number };
  holdingUp?: { enabled: boolean; value: number; step: number };
  holdingDown?: { enabled: boolean; value: number; step: number };
}

/** 表单对象由调用方持有（`useAlertRuleEditor` / `useQuickViewAlert` 的 reactive form），
 *  就地改字段故走 `defineModel`，避免 `vue/no-mutating-props` 误判。 */
const form = defineModel<AlertRuleFormShape>("form", { required: true });

const props = withDefaults(
  defineProps<{
    /** 「距现价多远」提示（键同 form；无该键即不渲染那行提示） */
    hints?: Record<string, string>;
    priceMeta: { precision: number; step: number };
    windowDays: number;
    /** 有没有持仓：没有则持有收益率两行整体禁用 */
    hasHolding?: boolean;
    latestText?: string;
    holdingText?: string;
    /** 带上「现价 …」那一行：抽屉头已经写过现价时关掉，避免同一信息说两遍 */
    showQuote?: boolean;
    /** 底部保存按钮：抽屉壳自出 footer 时可关掉 */
    showSave?: boolean;
    saving?: boolean;
    /** 表单没改过时置灰保存（「没编辑也能点保存」的口径修复） */
    saveDisabled?: boolean;
    /** 允许在行尾删除该类型的自有规则（详情页抽屉用；提醒中心列表已有卡级动作） */
    manageable?: boolean;
    /** 已有自有规则的类型：决定哪几行显示「删除」 */
    ownTypes?: WatchlistAlertType[];
  }>(),
  {
    hints: () => ({}),
    hasHolding: false,
    latestText: "",
    holdingText: "",
    showQuote: true,
    showSave: true,
    saving: false,
    saveDisabled: false,
    manageable: false,
    ownTypes: () => []
  }
);

const emit = defineEmits<{
  (e: "save"): void;
  (e: "delete-type", alertType: WatchlistAlertType): void;
}>();

function hasOwn(alertType: WatchlistAlertType): boolean {
  return props.manageable && props.ownTypes.includes(alertType);
}

/** 持有收益率两行只在调用方提供了 form.holdingUp 时才渲染（速览抽屉暂不支持） */
const hasHoldingRows = computed(() => !!form.value.holdingUp);

/** 到价阈值为 0 视为「没设过」：输入框显示占位符而不是一个像已配置的现价 */
function priceValue(value: number): number | undefined {
  return value > 0 ? value : undefined;
}

function setPrice(key: "priceUp" | "priceDown", value: number | null): void {
  form.value[key].value = Number(value ?? 0);
}

const MECHANICS_TIP =
  "到价提醒触发一次后自动关闭。单日跌幅 / 涨幅同一交易日只提醒一次，回撤同一周只提醒一次；持有收益率越线后按步进再次提醒。";
</script>

<template>
  <div class="arf-body">
    <p v-if="showQuote && latestText" class="arf-quote">{{ latestText }}</p>

    <div class="arf-group">
      <div class="arf-row">
        <el-switch v-model="form.priceUp.enabled" aria-label="涨到提醒" />
        <span class="arf-row__label">涨到</span>
        <el-input-number
          :model-value="priceValue(form.priceUp.value)"
          class="arf-row__num"
          :controls="false"
          :precision="priceMeta.precision"
          :step="priceMeta.step"
          :min="0"
          :disabled="!form.priceUp.enabled"
          :placeholder="form.priceUp.enabled ? '输入价格' : '未启用'"
          aria-label="涨到价格"
          @update:model-value="setPrice('priceUp', $event)"
        />
        <span class="arf-row__unit">元</span>
        <AlertRuleDeleteButton
          v-if="hasOwn('PRICE_UP')"
          @click="emit('delete-type', 'PRICE_UP')"
        />
      </div>
      <p v-if="hints.priceUp" class="arf-hint">{{ hints.priceUp }}</p>

      <div class="arf-row">
        <el-switch v-model="form.priceDown.enabled" aria-label="跌到提醒" />
        <span class="arf-row__label">跌到</span>
        <el-input-number
          :model-value="priceValue(form.priceDown.value)"
          class="arf-row__num"
          :controls="false"
          :precision="priceMeta.precision"
          :step="priceMeta.step"
          :min="0"
          :disabled="!form.priceDown.enabled"
          :placeholder="form.priceDown.enabled ? '输入价格' : '未启用'"
          aria-label="跌到价格"
          @update:model-value="setPrice('priceDown', $event)"
        />
        <span class="arf-row__unit">元</span>
        <AlertRuleDeleteButton
          v-if="hasOwn('PRICE_DOWN')"
          @click="emit('delete-type', 'PRICE_DOWN')"
        />
      </div>
      <p v-if="hints.priceDown" class="arf-hint">{{ hints.priceDown }}</p>
    </div>

    <div class="arf-group">
      <div class="arf-row">
        <el-switch v-model="form.pct.enabled" aria-label="单日跌幅提醒" />
        <span class="arf-row__label">单日跌幅</span>
        <el-input-number
          v-model="form.pct.value"
          class="arf-row__num"
          :controls="false"
          :precision="2"
          :min="0.5"
          :max="50"
          :disabled="!form.pct.enabled"
          aria-label="单日跌幅阈值"
        />
        <span class="arf-row__unit">% 以上</span>
        <AlertRuleDeleteButton
          v-if="hasOwn('CHANGE_PCT')"
          @click="emit('delete-type', 'CHANGE_PCT')"
        />
      </div>
      <p v-if="hints.pct" class="arf-hint">{{ hints.pct }}</p>

      <template v-if="form.rise">
        <div class="arf-row">
          <el-switch v-model="form.rise.enabled" aria-label="单日涨幅提醒" />
          <span class="arf-row__label">单日涨幅</span>
          <el-input-number
            v-model="form.rise.value"
            class="arf-row__num"
            :controls="false"
            :precision="2"
            :min="0.5"
            :max="50"
            :disabled="!form.rise.enabled"
            aria-label="单日涨幅阈值"
          />
          <span class="arf-row__unit">% 以上</span>
          <AlertRuleDeleteButton
            v-if="hasOwn('CHANGE_UP')"
            @click="emit('delete-type', 'CHANGE_UP')"
          />
        </div>
        <p v-if="hints.rise" class="arf-hint">{{ hints.rise }}</p>
      </template>
    </div>

    <div class="arf-group">
      <div class="arf-row">
        <el-switch v-model="form.drawdown.enabled" aria-label="回撤提醒" />
        <span class="arf-row__label">自高点回撤</span>
        <el-input-number
          v-model="form.drawdown.value"
          class="arf-row__num"
          :controls="false"
          :precision="2"
          :min="1"
          :max="90"
          :disabled="!form.drawdown.enabled"
          aria-label="回撤阈值"
        />
        <span class="arf-row__unit">% 以上（近 {{ windowDays }} 日）</span>
        <AlertRuleDeleteButton
          v-if="hasOwn('DRAWDOWN')"
          @click="emit('delete-type', 'DRAWDOWN')"
        />
      </div>
      <p v-if="hints.drawdown" class="arf-hint">{{ hints.drawdown }}</p>
    </div>

    <div v-if="hasHoldingRows" class="arf-group">
      <p v-if="holdingText" class="arf-quote">{{ holdingText }}</p>

      <template v-if="form.holdingUp">
        <div class="arf-row">
          <el-switch
            v-model="form.holdingUp.enabled"
            :disabled="!hasHolding"
            aria-label="持有收益率上涨提醒"
          />
          <span class="arf-row__label">收益率涨到</span>
          <el-input-number
            v-model="form.holdingUp.value"
            class="arf-row__num"
            :controls="false"
            :precision="2"
            :min="0.5"
            :max="500"
            :disabled="!hasHolding || !form.holdingUp.enabled"
            aria-label="持有收益率上涨阈值"
          />
          <span class="arf-row__unit">%</span>
          <span class="arf-row__suffix">之后每再涨</span>
          <el-input-number
            v-model="form.holdingUp.step"
            class="arf-row__num arf-row__num--step"
            :controls="false"
            :precision="2"
            :min="0.5"
            :max="100"
            :disabled="!hasHolding || !form.holdingUp.enabled"
            aria-label="持有收益率上涨步进"
          />
          <span class="arf-row__unit">% 再提醒一次</span>
          <AlertRuleDeleteButton
            v-if="hasOwn('HOLDING_RETURN_UP')"
            @click="emit('delete-type', 'HOLDING_RETURN_UP')"
          />
        </div>
        <p v-if="hints.holdingUp" class="arf-hint">{{ hints.holdingUp }}</p>
      </template>

      <template v-if="form.holdingDown">
        <div class="arf-row">
          <el-switch
            v-model="form.holdingDown.enabled"
            :disabled="!hasHolding"
            aria-label="持有收益率下跌提醒"
          />
          <span class="arf-row__label">收益率跌到</span>
          <el-input-number
            v-model="form.holdingDown.value"
            class="arf-row__num"
            :controls="false"
            :precision="2"
            :min="0.5"
            :max="500"
            :disabled="!hasHolding || !form.holdingDown.enabled"
            aria-label="持有收益率下跌阈值"
          />
          <span class="arf-row__unit">%</span>
          <span class="arf-row__suffix">之后每再跌</span>
          <el-input-number
            v-model="form.holdingDown.step"
            class="arf-row__num arf-row__num--step"
            :controls="false"
            :precision="2"
            :min="0.5"
            :max="100"
            :disabled="!hasHolding || !form.holdingDown.enabled"
            aria-label="持有收益率下跌步进"
          />
          <span class="arf-row__unit">% 再提醒一次</span>
          <AlertRuleDeleteButton
            v-if="hasOwn('HOLDING_RETURN_DOWN')"
            @click="emit('delete-type', 'HOLDING_RETURN_DOWN')"
          />
        </div>
        <p v-if="hints.holdingDown" class="arf-hint">
          {{ hints.holdingDown }}
        </p>
      </template>
    </div>

    <div v-if="showSave" class="arf-foot">
      <el-button
        type="primary"
        size="large"
        :loading="saving"
        :disabled="saving || saveDisabled"
        @click="emit('save')"
      >
        保存提醒
      </el-button>
      <BasisTip :text="MECHANICS_TIP" aria-label="提醒触发与去重规则" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.arf-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.arf-group + .arf-group {
  padding-top: var(--space-3);
  border-top: 1px dashed var(--border-light);
}

.arf-quote {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
  color: var(--text-secondary);
}

.arf-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding: 2px 0;
}

.arf-row + .arf-row {
  margin-top: var(--space-1);
}

.arf-row__label {
  flex: 0 0 92px;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.arf-row__suffix {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.arf-row__num {
  width: 108px;
}

.arf-row__num--step {
  width: 84px;
}

.arf-row__unit {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.arf-hint {
  padding-left: 48px;
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.arf-foot {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-1);
}
</style>
