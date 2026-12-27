<!--
  关键数字一览（#4167，design.md §5 / §8.6）：6 张指标卡 + 内联 SVG 迷你走势。
  数字全部来自事实层与序列 props，sparkline 只画形状，不参与口径计算。
-->
<template>
  <div class="rkpi">
    <div v-for="item in items" :key="item.label" class="rkpi__card">
      <span class="rkpi__k">{{ item.label }}</span>
      <span
        class="rkpi__v"
        :class="
          item.tone === 'up' ? 'is-up' : item.tone === 'down' ? 'is-down' : ''
        "
        >{{ item.value }}</span
      >
      <span class="rkpi__d">{{ item.desc }}</span>
      <svg
        v-if="item.spark.length >= 2"
        class="rkpi__spark"
        viewBox="0 0 160 34"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <path :d="sparkPath(item.spark)" class="rkpi__area" />
        <path :d="sparkLine(item.spark)" class="rkpi__line" />
      </svg>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { excessColor, fmt } from "../composables/useManagerReport";

defineOptions({ name: "ReportKeyNumbers" });

const props = defineProps<{
  navTotal: number | null;
  benchTotal: number | null;
  alphaAnnual: number | null;
  maxDrawdown: number | null;
  rollingLast: number | null;
  sampleDays: number | null;
  navPoints: Array<[string, number]> | undefined;
  drawdownPoints: Array<[string, number]> | undefined;
  rollingPoints: Array<[string, number]> | undefined;
}>();

function thin(points: Array<[string, number]> | undefined): number[] {
  const list = points || [];
  if (list.length < 2) return [];
  const step = Math.max(1, Math.ceil(list.length / 48));
  const out = list.filter((_, i) => i % step === 0).map(p => p[1]);
  const last = list[list.length - 1][1];
  if (out[out.length - 1] !== last) out.push(last);
  return out;
}

function coords(values: number[]): Array<[number, number]> {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  return values.map((v, i) => [
    (i / Math.max(1, values.length - 1)) * 160,
    31 - ((v - min) / span) * 28
  ]);
}

function sparkLine(values: number[]): string {
  const pts = coords(values);
  return `M${pts.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("L")}`;
}

function sparkPath(values: number[]): string {
  return `${sparkLine(values)}L160,34L0,34Z`;
}

const items = computed(() => {
  const navSpark = thin(props.navPoints);
  const ddSpark = thin(props.drawdownPoints);
  const rollingSpark = thin(props.rollingPoints);
  const diff =
    props.navTotal != null && props.benchTotal != null
      ? (props.navTotal - props.benchTotal) * 100
      : null;
  return [
    {
      label: "任职以来累计",
      value: fmt(props.navTotal, 2),
      desc: "起点 = 1",
      tone: props.navTotal != null && props.navTotal >= 1 ? "up" : "down",
      spark: navSpark
    },
    {
      label: "相对基准超额",
      value: diff == null ? "—" : `${fmt(diff, 2, true)} pp`,
      desc: "同期基准累计",
      tone: diff == null ? "" : diff >= 0 ? "up" : "down",
      spark: rollingSpark
    },
    {
      label: "年化 α",
      value: `${fmt(props.alphaAnnual, 2, true)}%`,
      desc: "扣因子后历史超额",
      tone:
        props.alphaAnnual == null ? "" : props.alphaAnnual >= 0 ? "up" : "down",
      spark: []
    },
    {
      label: "最大回撤",
      value: `${fmt(props.maxDrawdown, 2)}%`,
      desc: "历史最深跌幅",
      tone: "down",
      spark: ddSpark
    },
    {
      label: "近一年滚动超额",
      value: fmt(props.rollingLast, 2, true) + "%",
      desc: "252 交易日窗口",
      tone:
        props.rollingLast == null ? "" : props.rollingLast >= 0 ? "up" : "down",
      spark: rollingSpark
    },
    {
      label: "归因样本",
      value: props.sampleDays == null ? "—" : `${props.sampleDays} 天`,
      desc: "样本偏少时统计意义有限",
      tone: "",
      spark: []
    }
  ];
});

void excessColor;
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.rkpi {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: var(--space-2);
}

.rkpi__card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.rkpi__k {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.rkpi__v {
  font-family: var(--font-number);
  font-size: var(--text-num-strong);
  font-weight: 600;
  color: var(--text-primary);
}

.rkpi__v.is-up {
  color: var(--color-rise-ink);
}

.rkpi__v.is-down {
  color: var(--color-fall-ink);
}

.rkpi__d {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.rkpi__spark {
  display: block;
  width: 100%;
  height: 30px;
  margin-top: var(--space-1);
}

.rkpi__area {
  opacity: 0.5;
  fill: var(--brand-100);
}

.rkpi__line {
  fill: none;
  stroke: var(--brand-600);
  stroke-width: 1.6;
  vector-effect: non-scaling-stroke;
}

@include bp.below("lg") {
  .rkpi {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
