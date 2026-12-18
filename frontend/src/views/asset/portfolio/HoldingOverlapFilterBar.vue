<template>
  <!--
    重叠度「决策分层」筛选条（重设计 #3702）：第一屏先答「有多少要处理」，
    其余分档降为次级筛选。原五个等权药丸里最大的数字是「弱提醒 1176」，
    真正要处置的「配置重复 1」反而最不起眼——主次颠倒。
    从 HoldingOverlapPanel 拆出的原因之一：筛选胶囊重设计后样式变长，
    单文件会越过 400 行页面规模门禁（#980）。
  -->
  <div
    v-if="options.length"
    class="overlap-panel__tally-bar"
    role="group"
    aria-label="重叠度分档筛选"
  >
    <p v-if="actionableCount > 0" class="overlap-panel__actionable">
      <span class="overlap-panel__actionable-num">{{ actionableCount }}</span>
      <span class="overlap-panel__actionable-text">
        对需要处置 · 重复投入 {{ actionableAmount }}
      </span>
    </p>
    <ul class="overlap-panel__tally">
      <li v-for="chip in options" :key="chip.key">
        <button
          type="button"
          class="overlap-panel__tally-item"
          :class="{ 'is-active': modelValue === chip.key }"
          :aria-pressed="modelValue === chip.key"
          :disabled="chip.count === 0 && chip.key !== 'all'"
          @click="emit('update:modelValue', chip.key)"
        >
          <span class="overlap-panel__tally-label">{{ chip.label }}</span>
          <span class="overlap-panel__tally-num">{{ chip.count }}</span>
        </button>
      </li>
    </ul>
  </div>
</template>

<script setup lang="ts">
import type {
  OverlapFilterKey,
  OverlapFilterOption
} from "./holdingOverlapModel";

defineOptions({ name: "HoldingOverlapFilterBar" });

defineProps<{
  options: OverlapFilterOption[];
  modelValue: OverlapFilterKey;
  actionableCount: number;
  actionableAmount: string;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: OverlapFilterKey];
}>();
</script>

<style scoped lang="scss">
.overlap-panel {
  /* 决策分层（重设计 #3702）：强调块在上，次级筛选在下 */
  &__tally-bar {
    margin-bottom: var(--space-standard);
  }

  &__actionable {
    display: flex;
    gap: 8px;
    align-items: baseline;
    padding: 10px 14px;
    margin: 0 0 10px;
    background: var(--bg-subtle);
    border-left: 3px solid var(--color-danger);
    border-radius: var(--radius-button);
  }

  &__actionable-num {
    font-size: var(--text-num-strong);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--color-danger-ink);
  }

  &__actionable-text {
    font-size: var(--text-body);
    color: var(--text-primary);
  }

  /* 次级筛选：走 design.md「水平滑动胶囊栏 / 分组胶囊 Tab」语言——
     32px 胶囊（--radius-pill）、字号 --text-label，选中态是软按钮
     （--brand-100 底 + --brand-700 字 + --brand-400 描边 + 600 字重），
     未选中透明底、仅 hover 给 --bg-hover。它是次级筛选，弱化到「可点但不抢眼」。 */
  &__tally {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 0;
    margin: 0;
    list-style: none;
  }

  &__tally-item {
    display: inline-flex;
    gap: 6px;
    align-items: center;
    height: 32px;
    padding: 0 12px;
    font-size: var(--text-label);
    line-height: 1;
    color: var(--text-secondary);
    white-space: nowrap;
    cursor: pointer;
    background: transparent;
    border: 1px solid transparent;
    border-radius: var(--radius-pill);
    transition:
      background-color 150ms ease,
      color 150ms ease,
      border-color 150ms ease;

    &:hover:not(:disabled) {
      background: var(--bg-hover);
    }

    &.is-active {
      font-weight: 600;
      color: var(--brand-700);
      background: var(--brand-100);
      border-color: var(--brand-400);
    }

    &.is-active:hover:not(:disabled) {
      background: var(--brand-200);
    }

    &:focus-visible {
      outline: 1px solid var(--brand-400);
      outline-offset: 1px;
    }

    /* 0 值档禁用：用 --text-disabled（对比度仍可读），不再整块 opacity 压暗 */
    &:disabled {
      color: var(--text-disabled);
      cursor: not-allowed;
    }
  }

  &__tally-label {
    font-size: var(--text-label);
  }

  /* 计数徽章：与分组胶囊 Tab / SegmentedControl 同语言——
     tabular-nums，未选中 --text-tertiary-ink、选中 --brand-700 */
  &__tally-num {
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
  }

  &__tally-item.is-active &__tally-num {
    color: var(--brand-700);
  }

  &__tally-item:disabled &__tally-num {
    color: var(--text-disabled);
  }
}
</style>
