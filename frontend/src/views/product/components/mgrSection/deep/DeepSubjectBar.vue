<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  ManagerDeepAnalysisResult,
  ManagerLegOption,
  ManagerLegs
} from "@/api/products/managerDeep";
import { plainBasisText } from "../deepModel";

/**
 * 深度分析顶部信息栏：分析对象（基金名 / 窗口 / 数据日期）+ 对比基准选择。
 *
 * 算法版本与缓存命中是内部实现细节，不上页面；用户只需要知道
 * 「看的是哪只基金、哪段区间、按什么基准对比」。
 */
const props = defineProps<{
  subject: ManagerDeepAnalysisResult["subject"];
  window: ManagerDeepAnalysisResult["window"];
  asOf: string | null;
  legsInfo: ManagerLegs | null;
  legsOptions: ManagerLegOption[];
  loading: boolean;
}>();

const legsKey = defineModel<string>("legs", { required: true });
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
    ? `${props.window.start} ~ ${props.window.end}（${props.window.years} 年）`
    : ""
);

/** 悬停说明：当前方案 + 比较基准 / 风格参照 / 小盘参照（统一清掉内部行话） */
const legsTip = computed(() => {
  const l = props.legsInfo;
  if (!l) return "";
  const head = `当前方案：${l.label}`;
  const note = plainBasisText(l.note);
  if (note) return `${head}。${note}`;
  return [
    head,
    `比较基准：${l.market_label || "偏股混合型基金指数"}`,
    `成长价值参照：${plainBasisText(l.style_label)}`,
    `小盘参照：${plainBasisText(l.size_label)}`
  ].join("。");
});

function onChange() {
  emit("change");
}
</script>

<template>
  <div class="dsb">
    <div class="dsb__subject">
      <span class="dsb__fund">{{ subjectText }}</span>
      <span v-if="windowText" class="dsb__meta">{{ windowText }}</span>
      <span v-if="asOf" class="dsb__meta">数据截至 {{ asOf }}</span>
    </div>

    <label v-if="legsOptions.length > 1" class="dsb__bench">
      <span class="dsb__bench-label">
        对比基准
        <BasisTip :text="legsTip" aria-label="对比基准说明" />
      </span>
      <select
        v-model="legsKey"
        class="dsb__select"
        :disabled="loading"
        @change="onChange"
      >
        <option v-for="opt in legsOptions" :key="opt.key" :value="opt.key">
          {{ opt.label }}
        </option>
      </select>
    </label>
    <span v-else-if="legsTip" class="dsb__bench-label">
      对比基准
      <BasisTip :text="legsTip" aria-label="对比基准说明" />
    </span>
  </div>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dsb {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3);
  margin-top: var(--space-3);
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dsb__subject {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  align-items: baseline;
  min-width: 0;
}

.dsb__fund {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dsb__meta {
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.dsb__bench {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
}

.dsb__bench-label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dsb__select {
  height: 28px;
  padding: 0 var(--space-2);
  font-size: var(--text-small);
  color: var(--text-primary);
  cursor: pointer;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-pill);

  &:hover:not(:disabled) {
    border-color: var(--border-default);
  }

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
  }

  &:disabled {
    cursor: wait;
    opacity: 0.6;
  }
}
</style>
