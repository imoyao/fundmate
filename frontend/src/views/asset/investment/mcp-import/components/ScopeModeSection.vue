<!--
  导入方式区块：按账本策略渲染（空账本默认期初建仓、可选历史流水；非空账本只给历史流水）。

  非空账本不再把「期初建仓」摆成禁用卡：不可用的选项直接不出现，避免用户以为
  选错了哪里；账本状态未读回来前禁用提交，不猜默认值。
-->
<template>
  <section class="scope-mode">
    <h2 class="scope-mode__title">导入方式</h2>

    <p v-if="loading && !policy" class="scope-mode__status" role="status">
      正在确认账本状态…
    </p>

    <div v-else-if="error" class="scope-mode__error" role="alert">
      <span>{{ error }}</span>
      <el-button link type="primary" @click="emit('retry')">
        重新读取
      </el-button>
    </div>

    <template v-else-if="policy && choices">
      <div v-if="choices.fixed" class="scope-mode__fixed">
        <span class="scope-mode__fixed-body">
          <strong>历史流水</strong>
          <small v-if="policy.opening_date">
            {{
              `账本已于 ${policy.opening_date} 期初建仓；建仓日及以前的成交已包含在持仓里，只能导入该日之后的成交。`
            }}
          </small>
          <small v-else>账本已有流水或持仓，按成交逐笔导入。</small>
        </span>
      </div>

      <el-radio-group
        v-else
        :model-value="mode"
        class="scope-modes"
        @update:model-value="onMode"
      >
        <el-radio
          v-for="option in choosingOptions"
          :key="option.value"
          :value="option.value"
          class="scope-mode-card"
          :class="{ 'is-active': mode === option.value }"
        >
          <span class="scope-mode-card__body">
            <strong>{{ option.title }}</strong>
            <small>{{ option.desc }}</small>
          </span>
          <IconifyIconOffline
            v-if="mode === option.value"
            icon="ep:success-filled"
            class="scope-mode-card__mark"
          />
        </el-radio>
      </el-radio-group>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpFlowPolicy } from "@/api/mcp";
import { flowChoicesOf } from "../flowPolicy";
import type { FlowMode } from "../composables/useFlowImport";

defineOptions({ name: "McpScopeModeSection" });

const props = defineProps<{
  mode: FlowMode;
  policy: McpFlowPolicy | null;
  loading: boolean;
  error: string;
}>();

const emit = defineEmits<{
  "update:mode": [value: FlowMode];
  retry: [];
}>();

const COPY: Record<FlowMode, { title: string; desc: string }> = {
  opening: {
    title: "期初建仓",
    desc: "按上游持仓一次性建仓，适合空账本"
  },
  history: {
    title: "历史流水",
    desc: "按成交流水逐笔导入，补记历史资金流与收益"
  }
};

const choices = computed(() =>
  props.policy ? flowChoicesOf(props.policy) : null
);

const choosingOptions = computed(() =>
  (choices.value?.options ?? []).map(value => ({
    value,
    ...COPY[value]
  }))
);

function onMode(value: string | number | boolean | undefined): void {
  emit("update:mode", value === "opening" ? "opening" : "history");
}
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.scope-mode {
  min-width: 0;
}

.scope-mode__title {
  margin: 0 0 var(--space-3);
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.scope-mode__status,
.scope-mode__error {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scope-mode__error {
  color: var(--color-danger-ink);
}

/* 非空账本：固定方式只做说明，不是可点击的假选项 */
.scope-mode__fixed {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-3) var(--space-4);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.scope-mode__fixed-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  line-height: 1.5;

  strong {
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-primary);
  }

  small {
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}

/* ── 可选方式：等分可选卡（沿用原导入方式卡语言） ── */
.scope-modes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  align-items: stretch;
  width: 100%;
}

.scope-mode-card {
  position: relative;
  height: auto;
  padding: var(--space-3) var(--space-4);
  margin-right: 0;
  border: 1.5px solid var(--border-default);
  border-radius: var(--radius-md);
  transition:
    border-color 150ms ease,
    background-color 150ms ease;

  &:deep(.el-radio__input) {
    display: none;
  }

  &:deep(.el-radio__label) {
    display: block;
    padding-left: 0;
    white-space: normal;
  }

  &:hover {
    border-color: var(--brand-400);
  }

  &:focus-within {
    box-shadow: var(--focus-ring);
  }

  &.is-active {
    background-color: var(--brand-100);
    border-color: var(--brand-700);
  }
}

.scope-mode-card__body {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding-right: var(--space-4);
  line-height: 1.5;

  strong {
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-primary);
  }

  small {
    font-size: var(--text-label);
    line-height: 1.5;
    color: var(--text-secondary);
  }
}

.scope-mode-card__mark {
  position: absolute;
  top: var(--space-3);
  right: var(--space-3);
  font-size: var(--text-small);
  color: var(--brand-700);
}

@include bp.below("sm") {
  .scope-modes {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
