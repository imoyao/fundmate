<!--
  同步导入 · 第 1 步：选范围（#3328，2026-11-30 重设计 + 同日晚二次收口）。

  三步控件：导入方式 → 日期区间 → 操作条；勾选规则是解释，退到卡片外。账户与账本
  由入口带来，不再让用户选（页头已确认）。导入方式不再让用户盲选：按账本策略
  渲染（空账本默认期初建仓、可选历史流水；非空账本只给历史流水）。
-->
<template>
  <div class="scope">
    <section class="scope-card">
      <ScopeModeSection
        :mode="mode"
        :policy="policy"
        :loading="policyLoading"
        :error="policyError"
        @update:mode="onMode"
        @retry="emit('retry-policy')"
      />

      <div v-if="mode === 'history'" class="scope-section scope-range-section">
        <div class="scope-section__head">
          <h2 class="scope-section__title">日期区间</h2>
          <div class="scope-presets" role="group" aria-label="常用区间">
            <button
              v-for="preset in presets"
              :key="preset.key"
              type="button"
              class="scope-preset"
              :class="{ 'is-active': isPresetActive(preset) }"
              @click="emit('update:range', preset.range)"
            >
              {{ preset.label }}
            </button>
          </div>
        </div>

        <div class="scope-range">
          <el-date-picker
            :model-value="range ?? undefined"
            type="daterange"
            size="large"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            class="scope-picker"
            @update:model-value="onRange"
          />
          <p class="scope-hint">
            {{
              policy?.opening_date
                ? `开始日期需晚于建仓日 ${policy.opening_date}；该日及以前的成交已包含在期初持仓里。`
                : "默认今年，可按需收窄；上游一次最多翻 20 页（约 4000 行）。"
            }}
          </p>
        </div>
      </div>

      <p v-else-if="policy" class="scope-hint scope-opening-hint">
        {{ openingHint }}
      </p>

      <footer class="scope-actions">
        <div class="scope-actions__left">
          <p class="scope-actions__note">
            <IconifyIconOffline icon="ep:view" />
            这一步只做预览，不会写入账本：拉取后逐笔勾选，点「导入」才落库。
          </p>
          <div
            v-if="loading && previewTotal > 0"
            class="scope-actions__progress"
          >
            <el-progress
              :percentage="previewPercent"
              :stroke-width="10"
              :format="progressLabel"
            />
            <p class="scope-actions__progress-note">可放心等待，不会丢失进度</p>
          </div>
        </div>
        <el-button
          type="primary"
          size="large"
          class="scope-actions__submit"
          :loading="loading"
          :disabled="!policy"
          @click="emit('load')"
        >
          {{ mode === "history" ? "拉取流水" : "拉取期初持仓" }}
        </el-button>
      </footer>
    </section>

    <ul class="scope-tips">
      <li>预览默认只勾「新增」行，「本地已有」需要你自己确认后再导。</li>
      <li>多记一笔会带偏持仓与成本；漏勾不用返工，再导一次即可。</li>
      <li>「无法导入」的行缺数量 / 单价，或操作名未识别，需要人工补。</li>
    </ul>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpFlowPolicy } from "@/api/mcp";
import { rangePresets, type RangePreset } from "../flowRange";
import type { FlowMode } from "../composables/useFlowImport";
import ScopeModeSection from "./ScopeModeSection.vue";

defineOptions({ name: "McpScopeStep" });

const props = defineProps<{
  mode: FlowMode;
  range: [string, string] | null;
  loading: boolean;
  /** 异步预览进度（详情条数）；total>0 且 loading 时显示进度文案 */
  previewDone: number;
  previewTotal: number;
  policy: McpFlowPolicy | null;
  policyLoading: boolean;
  policyError: string;
}>();

const emit = defineEmits<{
  "update:mode": [value: FlowMode];
  "update:range": [value: [string, string] | null];
  load: [];
  "retry-policy": [];
}>();

const openingHint = "份额与成本取上游持仓，日期取今天；不会生成历史买卖流水。";

const presets = rangePresets();

/** 详情拉取进度：整数百分比、封顶 100，避免上游多返回时越界。 */
const previewPercent = computed(() =>
  props.previewTotal > 0
    ? Math.min(100, Math.round((props.previewDone / props.previewTotal) * 100))
    : 0
);

/** 进度条内显示「已拉 N / 共 M 条」，比裸百分比更能说明在做什么。 */
function progressLabel(): string {
  return `正在拉取交易明细 ${props.previewDone} / ${props.previewTotal} 条`;
}

/** 快捷项高亮跟着当前区间走：手改日期后不再「假装还选中今年」 */
function isPresetActive(preset: RangePreset): boolean {
  const current = props.range;
  return Boolean(
    current && current[0] === preset.range[0] && current[1] === preset.range[1]
  );
}

function onMode(value: FlowMode): void {
  emit("update:mode", value);
}

function onRange(value: unknown): void {
  if (Array.isArray(value) && value.length === 2) {
    emit("update:range", [String(value[0]), String(value[1])]);
    return;
  }
  emit("update:range", null);
}
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.scope {
  /* 宽度与另一条导入通道（`import/components/UploadStep.vue`、`PreviewStep.vue` 的
     1100）保持一致：同一件事的两个入口，卡片边界不该跳。上一版按「只装三个控件」的
     理由收到 760，1440 屏上右侧空掉三分之一，看起来像没做完。 */
  max-width: 1100px;
}

.scope-card {
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
}

.scope-range-section {
  padding-top: var(--space-standard);
  margin-top: var(--space-standard);
  border-top: 1px solid var(--divider-default);
}

.scope-section__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

.scope-section__title {
  margin: 0 0 var(--space-3);
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.scope-section__head .scope-section__title {
  margin-bottom: 0;
}

/* ── 日期区间 ── */
.scope-presets {
  display: inline-flex;
  gap: var(--space-1);
}

.scope-preset {
  padding: var(--space-1) var(--space-2);
  font-family: inherit;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background-color: transparent;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    color 150ms ease,
    border-color 150ms ease,
    background-color 150ms ease;

  &:hover {
    color: var(--text-primary);
    border-color: var(--brand-400);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }

  &.is-active {
    color: var(--brand-ink);
    background-color: var(--brand-100);
    border-color: var(--brand-300);
  }
}

/* EP 的 daterange 自带 350px 固定宽、不随容器缩；el-date-picker 根节点**不带**本组件
   scope 属性，必须从自己的容器用 :deep() 穿透。 */
.scope-section :deep(.scope-picker) {
  --el-date-editor-daterange-width: 100%;

  width: 100%;

  /* 铺满整行会让起止日期被推到两端、中间空出半个屏幕；360 是 EP 原生宽度，
     两个日期挨在一起才读得出「从哪天到哪天」 */
  max-width: 360px;
}

.scope-section :deep(.el-range-input) {
  flex: 1 1 0;
  width: auto;
  min-width: 0;
  text-align: left;
}

.scope-range {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;

  .scope-hint {
    flex: 1 1 260px;
    margin: 0;
  }
}

.scope-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.scope-opening-hint {
  padding-top: var(--space-standard);
  margin: var(--space-standard) 0 0;
  border-top: 1px solid var(--divider-default);
}

/* ── 底部操作条 ── */
.scope-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding-top: var(--space-4);
  margin-top: var(--space-standard);
  border-top: 1px solid var(--divider-default);
}

.scope-actions__left {
  display: flex;
  flex: 1 1 240px;
  flex-direction: column;
  gap: var(--space-1);
}

.scope-actions__note {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scope-actions__progress {
  width: 100%;
  max-width: 360px;
}

.scope-actions__progress-note {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scope-actions__submit {
  min-width: 132px;
}

.scope-tips {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding-left: var(--space-4);
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-tertiary-ink);
}

@include bp.above("lg") {
  .scope-tips {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--space-4);
  }
}

/* 窄屏：操作按钮铺满 */
@include bp.below("sm") {
  .scope-actions__submit {
    width: 100%;
  }
}
</style>
