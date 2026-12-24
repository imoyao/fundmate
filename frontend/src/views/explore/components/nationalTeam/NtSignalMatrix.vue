<!-- frontend/src/views/explore/components/nationalTeam/NtSignalMatrix.vue -->
<!--
  第三源 fundfof「汪汪队跟踪」的核心高价值设计：
  ① 时间机器——拖动滑块 / 点击综合指数柱，回放任一历史交易日，全页联动；
  ② 7 类宽基信号灯矩阵——z 光谱条，|z|<2 正常 / 2~3 关注 / ≥3 异动 / ≥6 极端。
  z 值直接读服务端结果，前端只做展示切片与选中态，不重算统计。
-->
<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { fmtSigned } from "./format";
import { compositeLabel, sliceDay, zLevel } from "@/utils/fundfofSources";
import type { NtFundfofDashboard } from "@/types/nationalTeam";

const props = defineProps<{
  dashboard: NtFundfofDashboard;
  /** 受控回放日下标：由编排层统一持有，四区块联动的唯一真相源 */
  activeIdx: number;
}>();

const emit = defineEmits<{
  /** 请求回放某日（编排层更新 activeIdx 后回传，避免双向回灌成环） */
  (e: "day-change", idx: number, date: string): void;
}>();

const idx = computed(() => props.activeIdx);
const slice = computed(() => sliceDay(props.dashboard, idx.value));
const total = computed(() => props.dashboard.dates.length);
const latestDate = computed(() => props.dashboard.latest_day);
const isLatest = computed(() => idx.value === total.value - 1);

const compositeText = computed(() =>
  compositeLabel(slice.value?.composite ?? null)
);
function barClass(v: number | null): string {
  if (v == null) return "is-neutral";
  return v > 50 ? "is-buy" : v < 50 ? "is-sell" : "is-neutral";
}

const LEVEL_TEXT: Record<string, string> = {
  normal: "正常",
  watch: "关注",
  anomaly: "异动 3σ",
  extreme: "极端 6σ"
};

function onSlide(v: number) {
  if (v < 0 || v >= total.value || v === idx.value) return;
  emit("day-change", v, props.dashboard.dates[v]);
}
function onRangeInput(e: Event) {
  onSlide(Number((e.target as HTMLInputElement).value));
}
function jumpLatest() {
  onSlide(total.value - 1);
}
</script>

<template>
  <CardBlock class="nt-matrix">
    <SectionHeader title="托底信号 · 时间机器与信号灯矩阵">
      <template #action>
        <button
          v-if="!isLatest"
          type="button"
          class="nt-matrix__back"
          @click="jumpLatest"
        >
          回到最新
        </button>
      </template>
    </SectionHeader>

    <p class="nt-matrix__hint">
      拖动滑块或点击下方柱，回放任一历史交易日；红＝申购 / 资金流入，绿＝净赎回
      / 流出。 综合指数 0–100、50 为中性，中证 A500 为观察层不计入。
    </p>

    <!-- 时间机器滑块 -->
    <div class="nt-machine">
      <span class="nt-machine__date">{{ slice?.date || latestDate }}</span>
      <input
        class="nt-machine__range"
        type="range"
        min="0"
        :max="total - 1"
        :value="idx"
        :aria-label="`回放交易日，共 ${total} 个交易日`"
        @input="onRangeInput"
      />
      <span class="nt-machine__count">{{ total }} 日</span>
    </div>

    <!-- 综合指数大数 -->
    <div class="nt-composite">
      <div
        class="nt-composite__value"
        :class="barClass(slice?.composite ?? null)"
      >
        {{ slice?.composite ?? "—" }}
      </div>
      <div class="nt-composite__meta">
        <span class="nt-composite__title">托底信号综合指数</span>
        <span class="nt-composite__label">{{ compositeText }}</span>
      </div>
    </div>

    <!-- 当日 7 类信号灯 -->
    <div class="nt-matrix__grid">
      <div
        v-for="c in slice?.categories || []"
        :key="c.id"
        class="nt-signal"
        :class="{ 'is-watch': c.isWatch }"
      >
        <div class="nt-signal__head">
          <span class="nt-signal__name">{{ c.name }}</span>
          <span class="nt-signal__level" :class="`level-${zLevel(c.z)}`">{{
            LEVEL_TEXT[zLevel(c.z)]
          }}</span>
        </div>
        <div
          class="nt-signal__z"
          :class="c.z != null && c.z >= 0 ? 'is-buy' : 'is-sell'"
        >
          {{ c.z == null ? "—" : (c.z > 0 ? "+" : "") + c.z.toFixed(1) }}
        </div>
        <!-- z 光谱条：中线在 50%，向两侧按 |z| 延展 -->
        <div class="nt-spectrum">
          <span class="nt-spectrum__mid" />
          <span
            class="nt-spectrum__fill"
            :class="c.z != null && c.z >= 0 ? 'is-buy' : 'is-sell'"
            :style="{
              left:
                c.z != null && c.z < 0
                  ? `${50 - Math.min(50, Math.abs(c.z) * 8)}%`
                  : '50%',
              width: `${Math.min(50, Math.abs(c.z ?? 0) * 8)}%`
            }"
          />
        </div>
        <div class="nt-signal__foot">
          <span>{{ fmtSigned(c.inflowYi, 1) }} 亿</span>
          <span v-if="c.streak && c.streak >= 2" class="nt-signal__streak">
            连续{{ c.streak }}日同向
          </span>
          <span v-else>{{ c.nBuy ?? 0 }}购/{{ c.nSell ?? 0 }}赎</span>
        </div>
      </div>
    </div>

    <p class="nt-matrix__foot">
      信号为全市场申赎净额的统计异常，非特定机构专属；仅供研究，不构成投资建议。
    </p>
  </CardBlock>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.nt-matrix__hint,
.nt-matrix__foot {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-tertiary);
}

.nt-matrix__foot {
  margin-top: 12px;
}

.nt-matrix__back {
  padding: 4px 12px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.nt-machine {
  display: flex;
  gap: 12px;
  align-items: center;
  margin: 16px 0;
}

.nt-machine__date {
  min-width: 92px;
  font-family: var(--font-mono);
  font-size: var(--text-small);
  color: var(--text-primary);
}

.nt-machine__range {
  flex: 1;
  accent-color: var(--brand-700, #e34f38);
}

.nt-machine__count {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-composite {
  display: flex;
  gap: 14px;
  align-items: center;
  padding: 12px 16px;
  margin-bottom: 16px;
  background: var(--bg-soft);
  border-radius: var(--radius-md);
}

.nt-composite__value {
  font-size: var(--text-num-hero);
  font-weight: 500;
  font-variant-numeric: tabular-nums;

  &.is-buy {
    color: var(--color-rise-ink);
  }

  &.is-sell {
    color: var(--color-fall-ink);
  }

  &.is-neutral {
    color: var(--text-secondary);
  }
}

.nt-composite__meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nt-composite__title {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.nt-composite__label {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-matrix__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;

  @include bp.below("lg") {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  @include bp.below("sm") {
    grid-template-columns: 1fr;
  }
}

.nt-signal {
  padding: 10px 12px;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);

  &.is-watch {
    background: var(--bg-soft);
  }
}

.nt-signal__head {
  display: flex;
  gap: 6px;
  align-items: center;
  justify-content: space-between;
}

.nt-signal__name {
  font-size: var(--text-small);
  color: var(--text-primary);
}

.nt-signal__level {
  padding: 1px 6px;
  font-size: var(--text-label);
  color: var(--text-tertiary);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);

  &.level-watch {
    color: var(--color-warning-ink);
  }

  &.level-anomaly,
  &.level-extreme {
    color: #fff;
    background: var(--color-rise);
  }
}

.nt-signal__z {
  margin: 6px 0;
  font-size: var(--text-num-strong);
  font-weight: 500;
  font-variant-numeric: tabular-nums;

  &.is-buy {
    color: var(--color-rise-ink);
  }

  &.is-sell {
    color: var(--color-fall-ink);
  }
}

.nt-spectrum {
  position: relative;
  height: 8px;
  overflow: hidden;
  background: var(--border-light);
  border-radius: var(--radius-pill);
}

.nt-spectrum__mid {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 50%;
  width: 1px;
  background: var(--text-tertiary);
}

.nt-spectrum__fill {
  position: absolute;
  top: 0;
  bottom: 0;

  &.is-buy {
    background: var(--color-rise);
  }

  &.is-sell {
    background: var(--color-fall);
  }
}

.nt-signal__foot {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-signal__streak {
  color: var(--color-rise-ink);
}
</style>
