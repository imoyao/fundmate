<!--
  职业生涯时间轴与跨公司收益链（P7 #4197 PR-2）。

  三档窗口 3y / 5y（默认）/ all + 「包含历史任职」开关，均调同一真相源
  `/api/products/manager-career/`。段、空档与收尾画法全在 CareerTimeline.vue
  （与经理详情页共用，竖向）：无净值段空心节点 +「—」，空档是轴上一截虚线 + 时长；
  公转私无公开净值段显式留空，不跨段硬连；基准仅 885001.WI；
  跨公司稳定性只陈述事实，不是投资评分或建议。
  报告页比详情页多机构类型、风格、附注与窗口控件——多出来的字段走 `detailed` 开关。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import CareerTimeline from "./CareerTimeline.vue";
import {
  getManagerCareer,
  type CareerWindow,
  type ManagerCareerResult
} from "@/api/products/managerCareer";
import { pct } from "@/views/manager/composables/useManagerReportEvidence";

const props = defineProps<{ mgrCode: string }>();

const WINDOWS: Array<{ key: CareerWindow; label: string }> = [
  { key: "3y", label: "近 3 年（现行）" },
  { key: "5y", label: "近 5 年（默认）" },
  { key: "all", label: "全职业生涯" }
];

const windowKey = ref<CareerWindow>("5y");
const includeHistory = ref(true);
const loading = ref(false);
const failed = ref(false);
const data = ref<ManagerCareerResult | null>(null);

async function load() {
  if (!props.mgrCode) return;
  loading.value = true;
  failed.value = false;
  try {
    const res = await getManagerCareer(
      props.mgrCode,
      windowKey.value,
      includeHistory.value
    );
    data.value = res.data;
  } catch {
    data.value = null;
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => [props.mgrCode, windowKey.value, includeHistory.value], load, {
  immediate: true
});

const segments = computed(() => data.value?.segments ?? []);
const stability = computed(() => data.value?.stability ?? null);
const hasData = computed(
  () => Boolean(data.value) && data.value?.coverage !== "unavailable"
);
const windowReturn = computed(
  () => data.value?.window_stats?.return_pct ?? null
);
/** 后端 reason 枚举不直接上屏，统一翻成人话 */
const dataReason = computed(() => {
  const reason = data.value?.reason;
  if (!reason) return "本地暂无该经理的跨公司任职段。";
  if (reason === "no_stint_record") return "本地暂无该经理的任职段记录。";
  if (reason === "manager_not_found") return "未找到该经理的任职档案。";
  if (reason === "identity_unconfirmed")
    return "同名经理身份未确认，暂不合并跨公司任职段。";
  return reason;
});
</script>

<template>
  <CardBlock class="career-timeline">
    <SectionHeader title="职业生涯时间轴" />

    <div class="career-timeline__controls">
      <button
        v-for="item in WINDOWS"
        :key="item.key"
        type="button"
        class="career-timeline__btn"
        :class="{ 'is-active': windowKey === item.key }"
        @click="windowKey = item.key"
      >
        {{ item.label }}
      </button>
      <label class="career-timeline__toggle">
        <input v-model="includeHistory" type="checkbox" />
        包含历史任职
      </label>
    </div>

    <p v-if="loading" class="career-timeline__hint">
      正在读取跨公司任职与收益链…
    </p>
    <p v-else-if="failed" class="career-timeline__hint">
      职业履历暂时取不到，请稍后重试。
    </p>
    <p v-else-if="!hasData" class="career-timeline__hint">
      {{ dataReason }}
    </p>

    <template v-else>
      <p class="career-timeline__meta">
        身份状态：{{
          data?.identity_status === "confirmed"
            ? "已确认自然人（含历史任职）"
            : "单码单公司（未合并同名）"
        }}
        · 唯一可比基准：{{ data?.benchmark_code }} · 窗口收益
        {{ pct(windowReturn) }}
      </p>

      <!-- 段 / 空档 / 收尾全在 CareerTimeline：与经理详情页同一根轴、同一份排法。
           报告页多机构类型、风格与较长的无净值说明（detailed），整体口径并进总结的问号。 -->
      <CareerTimeline
        detailed
        :segments="segments"
        :gaps="data?.gaps ?? []"
        :stability="stability"
        :tip="data?.disclaimer || ''"
      />
    </template>
  </CardBlock>
</template>

<style scoped>
.career-timeline {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.career-timeline__controls {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.career-timeline__btn {
  padding: var(--space-1) var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: 4px;
}

.career-timeline__btn.is-active {
  font-weight: 600;
  color: var(--brand-700);
  border-color: var(--brand-500);
}

.career-timeline__toggle {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.career-timeline__hint,
.career-timeline__meta {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 段 / 空档 / 收尾的样式都在 CareerTimeline.vue——报告页不再另有一套色条与断点灰字 */
</style>
