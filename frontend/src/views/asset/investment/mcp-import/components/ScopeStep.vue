<!--
  同步导入 · 第 1 步：选范围（#3328）。

  只问两件事：导哪一段（历史流水 / 期初建仓）、哪几天。账户与账本从入口带过来，
  这一步不再让用户选——它们是对账页已经确认过的上下文，再问一遍就是本卡要消灭
  的那种负担。
-->
<template>
  <section class="flow-scope">
    <div class="flow-scope__modes">
      <el-radio-group
        :model-value="mode"
        size="small"
        @update:model-value="onMode"
      >
        <el-radio-button value="history">历史流水</el-radio-button>
        <el-radio-button value="opening">期初建仓</el-radio-button>
      </el-radio-group>
      <el-date-picker
        v-if="mode === 'history'"
        :model-value="range ?? undefined"
        type="daterange"
        size="small"
        value-format="YYYY-MM-DD"
        start-placeholder="开始日期"
        end-placeholder="结束日期"
        class="flow-scope__range"
        @update:model-value="onRange"
      />
      <el-button type="primary" :loading="loading" @click="emit('load')">
        拉取流水
      </el-button>
    </div>

    <p class="flow-scope__hint">{{ hint }}</p>

    <ul class="flow-scope__notes">
      <li>
        拉取只做预览，<strong>不会写账本</strong>；勾选后点「导入」才落库。
      </li>
      <li>默认日期区间为今年，可按需收窄；上游一次最多翻 20 页。</li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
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

const hint = computed(() =>
  props.mode === "opening"
    ? "按期初建仓写入：份额与成本取上游持仓，日期取今天。只用于「这个账本还没有任何流水」的场景；已有流水的账本请用历史流水，否则会重复建仓。"
    : "上游成交流水按笔导入。预览里标「本地已有」的是本地已存在同一笔（默认不勾），标「无法导入」的是没见过的操作名或解析不了的日期，需要人工处理。"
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

<style scoped>
.flow-scope__modes {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.flow-scope__range {
  width: 240px;
}

.flow-scope__hint {
  margin: var(--space-3) 0 var(--space-2);
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.flow-scope__notes {
  padding-left: var(--space-4);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-tertiary-ink);
}
</style>
