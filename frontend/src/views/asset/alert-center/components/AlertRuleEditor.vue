<!--
  单只标的的规则编辑器（源 CNB #1684；2026-12-19 增单日涨幅与持有收益率步进）。
  只负责渲染表单与转发保存事件；状态、距离提示与校验在 `useAlertRuleEditor`。
-->
<script setup lang="ts">
import type { WatchlistAlertOverviewRow } from "@/api/watchlistAlerts";
import { useAlertRuleEditor } from "../composables/useAlertRuleEditor";

defineOptions({ name: "AlertRuleEditor" });

const props = defineProps<{
  row: WatchlistAlertOverviewRow;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "save", payload: import("../alertCenterModel").AlertRuleDraft[]): void;
}>();

const {
  form,
  priceMeta,
  windowDays,
  hasHolding,
  hints,
  latestText,
  holdingText,
  buildDrafts
} = useAlertRuleEditor(() => props.row);

function save() {
  const drafts = buildDrafts();
  if (drafts) emit("save", drafts);
}
</script>

<template>
  <div class="ae-body">
    <p class="ae-quote">{{ latestText }}</p>

    <div class="ae-row">
      <el-switch v-model="form.priceUp.enabled" />
      <span class="ae-row__label">涨到</span>
      <el-input-number
        v-model="form.priceUp.value"
        class="ae-row__num"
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
      <el-switch v-model="form.priceDown.enabled" />
      <span class="ae-row__label">跌到</span>
      <el-input-number
        v-model="form.priceDown.value"
        class="ae-row__num"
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
      <el-switch v-model="form.pct.enabled" />
      <span class="ae-row__label">单日跌幅</span>
      <el-input-number
        v-model="form.pct.value"
        class="ae-row__num"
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
      <el-switch v-model="form.rise.enabled" />
      <span class="ae-row__label">单日涨幅</span>
      <el-input-number
        v-model="form.rise.value"
        class="ae-row__num"
        :controls="false"
        :precision="2"
        :min="0.5"
        :max="50"
        :disabled="!form.rise.enabled"
      />
      <span class="ae-row__unit">% 以上</span>
    </div>
    <p v-if="hints.rise" class="ae-hint">{{ hints.rise }}</p>

    <div class="ae-row">
      <el-switch v-model="form.drawdown.enabled" />
      <span class="ae-row__label">自高点回撤</span>
      <el-input-number
        v-model="form.drawdown.value"
        class="ae-row__num"
        :controls="false"
        :precision="2"
        :min="1"
        :max="90"
        :disabled="!form.drawdown.enabled"
      />
      <span class="ae-row__unit">% 以上（近 {{ windowDays }} 日）</span>
    </div>
    <p v-if="hints.drawdown" class="ae-hint">{{ hints.drawdown }}</p>

    <p class="ae-quote">{{ holdingText }}</p>

    <div class="ae-row">
      <el-switch v-model="form.holdingUp.enabled" :disabled="!hasHolding" />
      <span class="ae-row__label">持有收益率涨到</span>
      <el-input-number
        v-model="form.holdingUp.value"
        class="ae-row__num"
        :controls="false"
        :precision="2"
        :min="0.5"
        :max="500"
        :disabled="!hasHolding || !form.holdingUp.enabled"
      />
      <span class="ae-row__unit">%</span>
      <span class="ae-row__label">每再涨</span>
      <el-input-number
        v-model="form.holdingUp.step"
        class="ae-row__num ae-row__num--step"
        :controls="false"
        :precision="2"
        :min="0.5"
        :max="100"
        :disabled="!hasHolding || !form.holdingUp.enabled"
      />
      <span class="ae-row__unit">% 再提醒</span>
    </div>
    <p v-if="hints.holdingUp" class="ae-hint">{{ hints.holdingUp }}</p>

    <div class="ae-row">
      <el-switch v-model="form.holdingDown.enabled" :disabled="!hasHolding" />
      <span class="ae-row__label">持有收益率跌至</span>
      <el-input-number
        v-model="form.holdingDown.value"
        class="ae-row__num"
        :controls="false"
        :precision="2"
        :min="0.5"
        :max="500"
        :disabled="!hasHolding || !form.holdingDown.enabled"
      />
      <span class="ae-row__unit">% 以下</span>
      <span class="ae-row__label">每再跌</span>
      <el-input-number
        v-model="form.holdingDown.step"
        class="ae-row__num ae-row__num--step"
        :controls="false"
        :precision="2"
        :min="0.5"
        :max="100"
        :disabled="!hasHolding || !form.holdingDown.enabled"
      />
      <span class="ae-row__unit">% 再提醒</span>
    </div>
    <p v-if="hints.holdingDown" class="ae-hint">{{ hints.holdingDown }}</p>

    <div class="ae-foot">
      <el-button type="primary" size="large" :loading="saving" @click="save">
        保存提醒
      </el-button>
      <span class="ae-hint ae-hint--foot">
        到价提醒触发一次后自动关闭；跌幅 / 涨幅同一天、回撤同一周各只提醒一次；
        持有收益率越线后按步进再次提醒。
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
  flex-wrap: wrap;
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

.ae-row__num--step {
  width: 84px;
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
