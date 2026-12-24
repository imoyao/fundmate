<script setup lang="ts">
/**
 * 「费用明细，可修正」折叠区（转换确认页，#980 拆分自 ConversionForm.vue）。
 *
 * 为什么是折叠而不是常驻两个输入框：费率表算出的费用与确认单常差几分钱，
 * 所以要能改，但那是 1% 的场景；常驻会让 99% 的人以为这里必须填东西。
 *
 * 费用口径（design §4.2）：基金转换不另收申购费，总费用 = 赎回费 + 申购补差费，
 * 其中「申购补差费 = MAX(0, 转入申购费 − 转出申购费) × 折扣」。
 * 所以「申购补差费」就是记录申购费差额的唯一入口，不再单列「申购费」字段；
 * 转入份额 × 转入净值已对称地展示在上方净转入卡片，不在这里重复。
 */
import { IconifyIconOffline } from "@/components/ReIcon";

defineProps<{
  showDetail: boolean;
  /** 用户是否动过费用（动过则显示「已修正」与还原入口） */
  dirty: boolean;
  redeem: number;
  compensate: number;
  /** 算法估算值（人工修正后用于提示「原估算 → 现填」） */
  estimatedRedeem: number;
  estimatedCompensate: number;
}>();

const emit = defineEmits<{
  (e: "update:showDetail", value: boolean): void;
  (e: "update:redeem", value: number | undefined): void;
  (e: "update:compensate", value: number | undefined): void;
  /** 改过费用：父页标记 dirty 并按新费用重算 */
  (e: "edit"): void;
  /** 还原为算法估算值 */
  (e: "reset"): void;
}>();

/** 输入即标记 dirty（不能只等 blur/change）：否则快速输入后直接提交会漏带 fee_override */
function onRedeemInput(v: number | undefined) {
  emit("update:redeem", v);
  emit("edit");
}

function onCompensateInput(v: number | undefined) {
  emit("update:compensate", v);
  emit("edit");
}
</script>

<template>
  <!-- 可折叠的只有「明细与修正」，金额不折：合计已经在上面三个数里 -->
  <div class="fee-fold">
    <button
      type="button"
      class="fee-fold__head"
      :aria-expanded="showDetail"
      aria-controls="conversion-fee-detail"
      @click="emit('update:showDetail', !showDetail)"
    >
      <span>
        费用明细，可修正
        <span v-if="dirty" class="fee-fold__dirty">已修正</span>
      </span>
      <span class="fee-fold__action">
        {{ showDetail ? "收起" : "展开" }}
        <IconifyIconOffline
          :icon="showDetail ? 'ep:arrow-up' : 'ep:arrow-down'"
        />
      </span>
    </button>
    <div v-show="showDetail" id="conversion-fee-detail" class="fee-fold__body">
      <div class="fee-row">
        <span class="fee-row__label">赎回费</span>
        <div class="fee-cell">
          <span class="fee-sign">−¥</span>
          <el-input-number
            :model-value="redeem"
            class="fee-input"
            aria-label="赎回费（可修正）"
            :controls="false"
            :min="0"
            :step="0.01"
            :precision="2"
            @update:model-value="onRedeemInput"
          />
        </div>
      </div>
      <div class="fee-row">
        <span class="fee-row__label">申购补差费</span>
        <div class="fee-cell">
          <span class="fee-sign">−¥</span>
          <el-input-number
            :model-value="compensate"
            class="fee-input"
            aria-label="申购补差费（可修正）"
            :controls="false"
            :min="0"
            :step="0.01"
            :precision="2"
            @update:model-value="onCompensateInput"
          />
        </div>
      </div>
      <p class="fee-explain">
        转换不另收申购费，只补两只基金申购费的差额；若确认单列的是申购费，按实收金额填「申购补差费」。
      </p>
      <!-- 原估算 → 现填：左侧是费率表估算（不会随修改变化），右侧跟随输入实时更新。
           旧版只显示「原估算 赎回 x / 补差 y」，用户改了费用却看不到这行变化，误以为失效。 -->
      <div v-if="dirty" class="fee-correct" role="status">
        <span class="fee-correct__text">
          原估算 赎回 {{ estimatedRedeem.toFixed(2) }} →
          <strong>{{ redeem.toFixed(2) }}</strong> · 申购补差
          {{ estimatedCompensate.toFixed(2) }} →
          <strong>{{ compensate.toFixed(2) }}</strong>
        </span>
        <el-button link type="primary" size="small" @click="emit('reset')">
          还原
        </el-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 费用折叠：一行可点开，主体只在展开时出现 */
.fee-fold {
  border-top: 1px solid var(--border-light);
}

.fee-fold__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 12px 2px 4px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: 0;
  border-radius: var(--radius-xs);
}

.fee-fold__head:hover {
  color: var(--brand-ink);
}

/* 焦点环用 inset：外扩的 `--focus-ring` 会被卡片圆角裁掉一圈 */
.fee-fold__head:focus-visible {
  color: var(--brand-800);
  outline: none;
  box-shadow: inset 0 0 0 2px var(--brand-700);
}

.fee-fold__action {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  color: var(--brand-ink);
}

.fee-fold__dirty {
  padding: 0 6px;
  margin-left: 6px;
  font-size: var(--text-label);
  color: var(--color-warning-ink);
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
}

/* 展开区做成一块与三张金额卡同底的柔和面板，明确「这里可改」的边界；
   行不铺满整卡，标签与输入框贴在一起读，避免被拉成两件无关的东西。 */
.fee-fold__body {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  margin-top: 8px;
  background: var(--bg-soft);
  border-radius: var(--radius-md);
}

.fee-row {
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: flex-start;
  font-size: var(--text-small);
}

.fee-row__label {
  min-width: 76px;
  color: var(--text-secondary);
  white-space: nowrap;
}

/* ── 费用可编辑（#2348） ──
   输入框贴右、tab 数字等宽避免抖动。 */
.fee-cell {
  display: inline-flex;
  gap: 2px;
  align-items: center;
}

.fee-sign {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.fee-input {
  width: 96px;
}

.fee-input :deep(.el-input__inner) {
  font-variant-numeric: tabular-nums;
  text-align: right;
}

/* 申购补差费口径说明：只出现一次，不重复到卡片或背景提示里 */
.fee-explain {
  padding-top: 2px;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

/* 修正对比条：左侧原估算固定、右侧现填随输入更新；「已修正」只在折叠头出现一次 */
.fee-correct {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.fee-correct__text {
  line-height: 1.5;
}

.fee-correct strong {
  font-weight: 600;
  color: var(--brand-ink);
}
</style>
