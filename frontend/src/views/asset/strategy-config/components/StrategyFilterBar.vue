<template>
  <!--
    筛选区（PRD 6.1）：位置在 `SectionHeader` 之下、总览横条之上的一行。

    **受控展示**：本组件不持有请求态、不发请求，标签的 `loading` 由宿主传入；
    用户改动只 `emit`，由 `useStrategyDiagnosis` 决定要不要请求（设计 §7.1）。
    这样 `loading` 与请求序号只在一处，不会出现「旧响应关掉新请求的 loading」。
  -->
  <div class="filter-bar">
    <div class="filter-bar__field">
      <span class="filter-bar__label">策略</span>
      <el-select
        :model-value="selectedCodes ?? []"
        class="filter-bar__select"
        multiple
        collapse-tags
        collapse-tags-tooltip
        :placeholder="FILTER_LABELS.strategyPlaceholder"
        :disabled="disabled"
        @change="onStrategiesChange"
      >
        <el-option
          v-for="item in strategies"
          :key="item.code"
          :label="item.name"
          :value="item.code"
        />
      </el-select>
    </div>

    <div class="filter-bar__field filter-bar__field--status">
      <span class="filter-bar__label">状态</span>
      <!--
        分段控制器用全站唯一实现 `SegmentedControl`（#1717 / #1731）。
        设计文档写的是 `el-radio-group` button 样式，但本仓明令不许再造分段控制器
        （`scripts/guard_segmented.py` 拦回潮，且 el-radio-group 的实心选中态实测
        3.02:1 不达 AA），故按代码事实实现。
      -->
      <SegmentedControl
        :model-value="status"
        :options="statusOptions"
        size="small"
        aria-label="状态筛选"
        @change="onStatusPicked"
      />
      <span class="filter-bar__hint">{{ STATUS_FILTER_HINT }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 策略多选 + 状态两档（受控）。
 *
 * 只做三件事：把 `strategies` 渲染成选项、把用户选择原样 `emit` 出去、在窄屏排成
 * 两行（策略在上、各占满宽）。所有判定留在 composable 里——组件一旦自己判断
 * 「这次改动要不要发请求」，竞态就又回来了。
 */
import { computed } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import type { EngineStrategyMeta } from "@/api/strategyEngine";
import {
  FILTER_LABELS,
  STATUS_FILTER_HINT,
  STATUS_FILTER_LABELS,
  type StatusFilter
} from "./diagnosisModel";

defineOptions({ name: "StrategyFilterBar" });

const props = withDefaults(
  defineProps<{
    /** 可选策略（来自 `GET /engine/strategies/`） */
    strategies?: EngineStrategyMeta[];
    /** 当前勾选；`null` = 全选（尚未回填） */
    selectedCodes?: string[] | null;
    /** 当前状态档 */
    status?: StatusFilter;
    /** 诊断请求进行中：只锁控件，不改语义 */
    disabled?: boolean;
  }>(),
  {
    strategies: () => [],
    selectedCodes: null,
    status: "all",
    disabled: false
  }
);

const emit = defineEmits<{
  (e: "change", codes: string[]): void;
  (e: "status-change", status: StatusFilter): void;
}>();

const statusOptions = computed(() => [
  { label: STATUS_FILTER_LABELS.all, value: "all" as const },
  { label: STATUS_FILTER_LABELS.alerting, value: "alerting" as const }
]);

/**
 * `el-select` 的 `change` 载荷是 `unknown`：这里收敛成 `string[]`，
 * 不引入 `any`（`guard_ts_any` 会红），也不假设它一定是数组。
 */
function onStrategiesChange(value: unknown): void {
  const codes = Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
  // 「没变」的重复事件不打请求：el-select 在 collapse-tags 下偶尔会重发同值
  const current = props.selectedCodes ?? [];
  if (
    codes.length === current.length &&
    codes.every((code, index) => code === current[index])
  ) {
    return;
  }
  emit("change", codes);
}

function onStatusPicked(value: string): void {
  emit("status-change", value === "alerting" ? "alerting" : "all");
}
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding-bottom: var(--space-2);
  margin-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-light);

  /* 窄屏：两行各占满宽，策略选择器在上（PRD 6.1） */
  @include bp.below("md") {
    flex-direction: column;
    align-items: stretch;
  }
}

.filter-bar__field {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;

  @include bp.below("md") {
    &--status {
      margin-left: 0;
    }
  }

  &--status {
    margin-left: auto;
  }
}

.filter-bar__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.filter-bar__select {
  width: 220px;

  @include bp.below("md") {
    width: 100%;
  }
}

.filter-bar__hint {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
