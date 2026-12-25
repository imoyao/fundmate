<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  ManagerDeepAnalysisResult,
  ManagerLegOption
} from "@/api/products/managerDeep";
import { LEG_BASIS } from "../deepModel";

/**
 * 深度分析标的一行：所有图都以它为对象，不写清就成了「某只基金」的黑箱。
 *
 * 因子腿口径说明归位到选择器标签 ⓘ，算法版本作为轻量元信息同行显示，
 * 不在整页底部铺常驻口径脚注。
 */
const props = defineProps<{
  subject: ManagerDeepAnalysisResult["subject"];
  window: ManagerDeepAnalysisResult["window"];
  asOf: string | null;
  algoVersion: string;
  cached: boolean;
  legsOptions: ManagerLegOption[];
  legsNote: string | null;
  loading: boolean;
}>();

const legs = defineModel<string>("legs", { required: true });
const emit = defineEmits<{ change: [] }>();

const subjectText = computed(() => {
  const s = props.subject;
  if (!s?.fund_code) return "无可分析的在管基金";
  const name = s.fund_name || s.fund_code;
  // 代表作取不到时会退化成「净值点数最多的基金」，界面必须如实说
  return s.is_representative ? name : `${name}（净值最全，非代表作）`;
});

const windowText = computed(() =>
  props.window
    ? `${props.window.start} ~ ${props.window.end}（${props.window.years} 年窗口）`
    : ""
);

function onChange() {
  emit("change");
}
</script>

<template>
  <div class="dsbar__subject">
    <span class="dsbar__subject-name">{{ subjectText }}</span>
    <span class="dsbar__subject-meta">{{ windowText }}</span>
    <span v-if="asOf" class="dsbar__subject-meta">数据截至 {{ asOf }}</span>
    <span class="dsbar__subject-meta"
      >口径版本 {{ algoVersion }}{{ cached ? " · 命中缓存" : "" }}</span
    >
    <!-- 口径可切换（#4042）：换腿即换一套回归口径，说明文字跟着变 -->
    <label v-if="legsOptions.length > 1" class="dsbar__legs">
      <span class="dsbar__subject-meta">
        因子腿
        <BasisTip :text="LEG_BASIS" aria-label="因子腿口径说明" />
      </span>
      <select
        v-model="legs"
        class="dsbar__legs-select"
        :disabled="loading"
        @change="onChange"
      >
        <option v-for="opt in legsOptions" :key="opt.key" :value="opt.key">
          {{ opt.label }}
        </option>
      </select>
    </label>
  </div>
  <p v-if="legsNote" class="dsbar__legs-note">
    {{ legsNote }}（α 与象限都按这套口径计算）
  </p>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dsbar__subject {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  align-items: baseline;
  margin-top: var(--space-3);
}

.dsbar__subject-name {
  font-size: var(--text-label);
  color: var(--text-primary);
}

.dsbar__subject-meta {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsbar__legs {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.dsbar__legs-select {
  padding: 0 var(--space-1);
  font-size: var(--text-small);
  color: var(--text-secondary);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm, 4px);
}

.dsbar__legs-note {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
