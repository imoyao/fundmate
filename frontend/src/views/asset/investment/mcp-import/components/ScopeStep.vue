<!--
  同步导入 · 第 1 步：选范围（#3328 / UI 重设计 2026-11-30）。

  这一步只决定三件事：用哪种方式、拉哪段区间、点按钮。所以是**一列**，不是两列：
  老版把三个控件塞进 340px 侧栏、把三句话塞进 700px 右栏 —— 结果日期选择器
  （Element Plus 的 daterange 固定 350px）直接撑破卡片边框，而右栏的说明行长一百多字。

  版面（自上而下）：导入方式（两张可选卡）→ 日期区间（快捷区间 + 选择器）
  → 底部操作条（左边「只预览不写库」，右边主按钮）。勾选规则退到卡片下方一行，
  它们是解释，不是这一屏要做的决定。

  账户与账本从入口带过来，这一步不再让用户选 —— 它们是页头已经确认过的上下文。
-->
<template>
  <div class="scope">
    <section class="scope-card">
      <div class="scope-section">
        <h2 class="scope-section__title">导入方式</h2>

        <el-radio-group
          :model-value="mode"
          class="scope-modes"
          @update:model-value="onMode"
        >
          <el-radio
            v-for="option in modeOptions"
            :key="option.value"
            :value="option.value"
            class="scope-mode"
            :class="{ 'is-active': mode === option.value }"
          >
            <span class="scope-mode__body">
              <strong>{{ option.title }}</strong>
              <small>{{ option.desc }}</small>
            </span>
            <IconifyIconOffline
              v-if="mode === option.value"
              icon="ep:success-filled"
              class="scope-mode__mark"
            />
          </el-radio>
        </el-radio-group>
      </div>

      <div v-if="mode === 'history'" class="scope-section">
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
          默认今年，可按需收窄；上游一次最多翻 20 页（约 4000 行）。
        </p>
      </div>

      <p v-else class="scope-hint scope-hint--lead">{{ openingHint }}</p>

      <footer class="scope-actions">
        <p class="scope-actions__note">
          <IconifyIconOffline icon="ep:view" />
          这一步只做预览，不会写入账本：拉取后逐笔勾选，点「导入」才落库。
        </p>
        <el-button
          type="primary"
          size="large"
          class="scope-actions__submit"
          :loading="loading"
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
import { rangePresets, type RangePreset } from "../flowRange";
import type { FlowMode } from "../composables/useFlowImport";

const props = defineProps<{
  mode: FlowMode;
  range: [string, string] | null;
  loading: boolean;
}>();

const emit = defineEmits<{
  "update:mode": [value: FlowMode];
  "update:range": [value: [string, string] | null];
  load: [];
}>();

const modeOptions = [
  {
    value: "history" as const,
    title: "历史流水",
    desc: "按成交流水逐笔导入，适合已有流水的账本"
  },
  {
    value: "opening" as const,
    title: "期初建仓",
    desc: "按上游持仓一次性建仓，仅用于空账本"
  }
];

const openingHint =
  "按期初建仓写入：份额与成本取上游持仓、日期取今天。已有流水的账本请用历史流水，否则会重复建仓。";

const presets = rangePresets();

/** 快捷项高亮跟着当前区间走：手改日期后不再「假装还选中今年」 */
function isPresetActive(preset: RangePreset): boolean {
  const current = props.range;
  return Boolean(
    current && current[0] === preset.range[0] && current[1] === preset.range[1]
  );
}

function onMode(value: string | number | boolean | undefined): void {
  emit("update:mode", value === "opening" ? "opening" : "history");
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
  /* 只装三个控件的表单，铺满 1100px 会让每个控件都孤零零；760 是「一屏看完」的宽度。
     左对齐而不是居中：上面的标题与步骤条都在左边，卡片飘在中间会像另一套页面。 */
  max-width: 760px;
}

.scope-card {
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
}

.scope-section + .scope-section {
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

/* ── 导入方式：两张等分可选卡 ── */
.scope-modes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
  align-items: stretch;
  width: 100%;
}

.scope-mode {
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

.scope-mode__body {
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

.scope-mode__mark {
  position: absolute;
  top: var(--space-3);
  right: var(--space-3);
  font-size: var(--text-small);
  color: var(--brand-700);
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

/* Element Plus 的 daterange 自带 350px 固定宽（`.el-date-editor` 上的
   --el-date-editor-daterange-width），容器变窄它不会自己缩，会撑破卡片边框。
   注意必须从自己的容器用 :deep() 选择器穿透：el-date-picker 的根节点**不带**
   本组件的 scope 属性（实测 attrs 只有 class/tabindex），直接写 `.scope-picker`
   的 scoped 规则一条都匹配不上。 */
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

.scope-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.scope-hint--lead {
  margin: var(--space-3) 0 0;
  line-height: 1.7;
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

.scope-actions__note {
  display: flex;
  flex: 1 1 240px;
  gap: var(--space-1);
  align-items: center;
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scope-actions__submit {
  min-width: 132px;
}

/* 勾选规则是解释、不是这一屏要做的决定：放在卡片外，用项目符号保持可扫读 */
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

/* 窄屏：两张方式卡竖排，避免每张只剩半行字 */
@include bp.below("sm") {
  .scope-modes {
    grid-template-columns: minmax(0, 1fr);
  }

  .scope-actions__submit {
    width: 100%;
  }
}
</style>
