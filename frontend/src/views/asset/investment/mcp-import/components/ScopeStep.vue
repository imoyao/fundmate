<!--
  同步导入 · 第 1 步：选范围（#3328 / UI 重设计 #3332）。

  两列布局：左列只放「这一步要做的决定」（模式 + 日期 + 拉取），
  右列放「这次导入会做什么」——账户与账本分两行展示，说明用编号列表。
  老版把四件事挤在一行、下面留 2/3 空白，信息层级全靠字号，读起来很累。

  账户与账本从入口带过来，这一步不再让用户选——它们是对账页已经确认过的上下文。
-->
<template>
  <div class="scope-cols">
    <section class="flow-card scope-form">
      <h2 class="flow-card__title">导入设置</h2>

      <el-radio-group
        :model-value="mode"
        class="scope-modes"
        @update:model-value="onMode"
      >
        <el-radio value="history" class="scope-mode">
          <span class="scope-mode__body">
            <strong>历史流水</strong>
            <small>按成交流水逐笔导入，适合已有流水的账本</small>
          </span>
        </el-radio>
        <el-radio value="opening" class="scope-mode">
          <span class="scope-mode__body">
            <strong>期初建仓</strong>
            <small>从上游持仓一次性建仓，仅用于空账本</small>
          </span>
        </el-radio>
      </el-radio-group>

      <div v-if="mode === 'history'" class="scope-range">
        <label class="scope-range__label">日期区间</label>
        <el-date-picker
          :model-value="range ?? undefined"
          type="daterange"
          size="large"
          value-format="YYYY-MM-DD"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          class="scope-range__picker"
          @update:model-value="onRange"
        />
        <p class="scope-range__hint">
          默认今年，可按需收窄；上游一次最多翻 20 页。
        </p>
      </div>

      <el-button
        type="primary"
        size="large"
        class="scope-submit"
        :loading="loading"
        @click="emit('load')"
      >
        {{ mode === "history" ? "拉取流水" : "拉取期初持仓" }}
      </el-button>
    </section>

    <section class="flow-card scope-guide">
      <h2 class="flow-card__title">这次导入会做什么</h2>

      <dl class="scope-target">
        <div>
          <dt>上游账户</dt>
          <dd>{{ accountLabel }}</dd>
        </div>
        <div>
          <dt>落点账本</dt>
          <dd>{{ targetLabel }}</dd>
        </div>
      </dl>

      <p class="scope-note">
        <strong>这一步只做预览，不会写入账本。</strong>
        拉取后逐笔勾选，点「导入」才真正落库。
      </p>

      <p class="scope-mode-tip">{{ modeTip }}</p>

      <ol class="scope-list">
        <li>默认只勾<strong>新增</strong>行；「本地已有」需你自己确认。</li>
        <li>多记一笔会带偏持仓与成本，漏勾只需再导一次。</li>
        <li>「无法导入」的行是未识别的操作名或解析不了的日期，需人工处理。</li>
      </ol>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { FlowMode } from "../composables/useFlowImport";

const props = defineProps<{
  mode: FlowMode;
  range: [string, string] | null;
  loading: boolean;
  accountLabel: string;
  targetLabel: string;
}>();

const emit = defineEmits<{
  "update:mode": [value: FlowMode];
  "update:range": [value: [string, string] | null];
  load: [];
}>();

/** 两种模式的数据来源不同，右列说明跟着换，避免用户拿建仓逻辑去导流水 */
const modeTip = computed(() =>
  props.mode === "opening"
    ? "按期初建仓写入：份额与成本取上游持仓、日期取今天。已有流水的账本请用历史流水，否则会重复建仓。"
    : "上游成交流水按笔导入。标「本地已有」的是本地已存在同一笔，标「无法导入」的是没见过的操作名或解析不了的日期。"
);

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

.scope-cols {
  display: grid;
  grid-template-columns: 340px minmax(0, 1fr);
  gap: var(--space-3);
  align-items: start;

  @include bp.below("lg") {
    grid-template-columns: minmax(0, 1fr);
  }
}

.flow-card {
  padding: var(--space-4);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.flow-card__title {
  margin: 0 0 var(--space-4);
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.scope-modes {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: stretch;
}

.scope-mode {
  height: auto;
  padding: var(--space-3);
  margin-right: 0;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);

  &:deep(.el-radio__input) {
    align-self: flex-start;
    margin-top: 2px;
  }

  &:deep(.el-radio__label) {
    padding-left: var(--space-2);
  }
}

.scope-mode__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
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

.scope-range {
  margin-top: var(--space-4);
}

.scope-range__label {
  display: block;
  margin-bottom: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.scope-range__picker {
  width: 100%;
}

.scope-range__hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scope-submit {
  width: 100%;
  margin-top: var(--space-4);
}

.scope-target {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  padding: var(--space-3);
  margin: 0 0 var(--space-4);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);

  dt {
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }

  dd {
    margin: var(--space-1) 0 0;
    font-size: var(--text-body);
    font-weight: 600;
    color: var(--text-primary);
    overflow-wrap: anywhere;
  }
}

.scope-note {
  padding: var(--space-3);
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-secondary);
  background-color: var(--bg-subtle);
  border-left: 3px solid var(--color-warning-ink);
  border-radius: var(--radius-md);

  strong {
    color: var(--text-primary);
  }
}

.scope-mode-tip {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-secondary);
}

.scope-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-left: var(--space-4);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);

  strong {
    color: var(--text-primary);
  }
}
</style>
