<!--
  提醒规则的**字段呈现层**（源 CNB #1877，P1「共享表单」）。

  同一批阈值此前有**三套表单**（提醒规则页内联 `AlertRuleEditor` /
  自选速览抽屉 `QuickViewAlertSection` / 已删掉的 `AlertSettingsDialog`），字段各有漂移
  （后者只有 CHANGE_PCT + DRAWDOWN，没有 CHANGE_UP；速览抽屉缺单日涨幅）。
  现在字段、标签、步进、禁用条件只在这里写一遍，三处都渲染它。

  本组件**无业务状态**、不取数、不保存：`form` / `hints` / `priceMeta` 全由调用方传进来
  （各自沿用自己已有的 composable：提醒规则页 `useAlertRuleEditor`、速览抽屉
  `useQuickViewAlert`）。字段出现与否也由调用方决定——`form` 里没有的键就不渲染。
-->
<script setup lang="ts">
import { computed } from "vue";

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

/** 表单对象由调用方持有（`useAlertRuleEditor` / `useQuickViewAlert` 的 reactive form）；
 *  本组件只就地改字段，故走 `defineModel` —— 免得 `vue/no-mutating-props` 把「改调用方
 *  传进来的 reactive 对象字段」误判成改 prop。传法：`v-model:form="form"`。 */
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
    /** 底部保存按钮：抽屉壳自出 footer 时可关掉 */
    showSave?: boolean;
    saving?: boolean;
  }>(),
  {
    hints: () => ({}),
    hasHolding: false,
    latestText: "",
    holdingText: "",
    showSave: true,
    saving: false
  }
);

const emit = defineEmits<{
  (e: "save"): void;
}>();

/** 持有收益率两行只在调用方提供了 form.holdingUp 时才渲染（速览抽屉暂不支持） */
const hasHoldingRows = computed(() => !!props.form.holdingUp);
</script>

<template>
  <div class="arf-body">
    <p v-if="latestText" class="arf-quote">{{ latestText }}</p>

    <div class="arf-row">
      <el-switch v-model="form.priceUp.enabled" aria-label="涨到提醒" />
      <span class="arf-row__label">涨到</span>
      <el-input-number
        v-model="form.priceUp.value"
        class="arf-row__num"
        :controls="false"
        :precision="priceMeta.precision"
        :step="priceMeta.step"
        :min="0"
        :disabled="!form.priceUp.enabled"
        aria-label="涨到价格"
      />
      <span class="arf-row__unit">元</span>
    </div>
    <p v-if="hints.priceUp" class="arf-hint">{{ hints.priceUp }}</p>

    <div class="arf-row">
      <el-switch v-model="form.priceDown.enabled" aria-label="跌到提醒" />
      <span class="arf-row__label">跌到</span>
      <el-input-number
        v-model="form.priceDown.value"
        class="arf-row__num"
        :controls="false"
        :precision="priceMeta.precision"
        :step="priceMeta.step"
        :min="0"
        :disabled="!form.priceDown.enabled"
        aria-label="跌到价格"
      />
      <span class="arf-row__unit">元</span>
    </div>
    <p v-if="hints.priceDown" class="arf-hint">{{ hints.priceDown }}</p>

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
      </div>
      <p v-if="hints.rise" class="arf-hint">{{ hints.rise }}</p>
    </template>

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
    </div>
    <p v-if="hints.drawdown" class="arf-hint">{{ hints.drawdown }}</p>

    <template v-if="hasHoldingRows">
      <p v-if="holdingText" class="arf-quote">{{ holdingText }}</p>

      <div v-if="form.holdingUp" class="arf-row">
        <el-switch
          v-model="form.holdingUp.enabled"
          :disabled="!hasHolding"
          aria-label="持有收益率上涨提醒"
        />
        <span class="arf-row__label">持有收益率涨到</span>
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
        <span class="arf-row__label">每再涨</span>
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
        <span class="arf-row__unit">% 再提醒</span>
      </div>
      <p v-if="hints.holdingUp" class="arf-hint">{{ hints.holdingUp }}</p>

      <div v-if="form.holdingDown" class="arf-row">
        <el-switch
          v-model="form.holdingDown.enabled"
          :disabled="!hasHolding"
          aria-label="持有收益率下跌提醒"
        />
        <span class="arf-row__label">持有收益率跌至</span>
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
        <span class="arf-row__unit">% 以下</span>
        <span class="arf-row__label">每再跌</span>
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
        <span class="arf-row__unit">% 再提醒</span>
      </div>
      <p v-if="hints.holdingDown" class="arf-hint">
        {{ hints.holdingDown }}
      </p>
    </template>

    <div v-if="showSave" class="arf-foot">
      <el-button
        type="primary"
        size="large"
        :loading="saving"
        @click="emit('save')"
      >
        保存提醒
      </el-button>
      <span class="arf-hint arf-hint--foot">
        到价提醒触发一次后自动关闭；跌幅 / 涨幅同一天、回撤同一周各只提醒一次；
        持有收益率越线后按步进再次提醒。
      </span>
    </div>
  </div>
</template>

<style scoped lang="scss">
.arf-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.arf-quote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.arf-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.arf-row__label {
  min-width: 84px;
  font-size: var(--text-label);
  color: var(--text-primary);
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
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.arf-hint--foot {
  margin: 0;
}

.arf-foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
}
</style>
