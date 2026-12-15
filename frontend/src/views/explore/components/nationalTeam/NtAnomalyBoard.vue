<!-- frontend/src/views/explore/components/nationalTeam/NtAnomalyBoard.vue -->
<!--
  第三源 fundfof 高价值设计：
  ① 当日异动榜——当日 |z|≥3 的类别（无则明确提示"正常区间"）；
  ② 全历史信号热力图——7 类 × 近 N 交易日，颜色=当日类别 z（红申购/绿赎回，越深越极端），
     点击任意格回放当日。用 CSS grid 自绘，不引入 ECharts HeatmapChart（免改全局注册表）。
-->
<script setup lang="ts">
import { computed, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { fmtSigned } from "./format";
import { zLevel } from "@/utils/fundfofSources";
import { cellStyle, isAxisTick, levelText } from "./ntHeatmapModel";
import type { NtFundfofDashboard } from "@/types/nationalTeam";

const props = defineProps<{
  dashboard: NtFundfofDashboard;
  dayIdx: number;
}>();
const emit = defineEmits<{ (e: "pick", idx: number): void }>();

const WINDOWS = [
  { label: "近60日", value: 60 },
  { label: "近120日", value: 120 },
  { label: "近250日", value: 250 }
] as const;
const windowSize = ref<number>(120);

/** 最新交易日异动榜（|z|≥3） */
const dayAnomalies = computed(() => {
  const i = props.dashboard.dates.length - 1;
  return props.dashboard.categories
    .map(c => {
      const s = props.dashboard.series[c.id];
      const z = typeof s?.z?.[i] === "number" ? (s.z[i] as number) : null;
      return {
        id: c.id,
        name: c.name,
        isWatch: !!c.is_watch,
        z,
        inflow:
          typeof s?.inflow_yi?.[i] === "number"
            ? (s.inflow_yi[i] as number)
            : null,
        vol:
          typeof s?.to_x20?.[i] === "number" ? (s.to_x20[i] as number) : null,
        resonance: s?.resonance?.[i] || ""
      };
    })
    .filter(r => r.z != null && Math.abs(r.z) >= 3)
    .sort((a, b) => Math.abs(b.z!) - Math.abs(a.z!));
});

/** 热力图窗口：末尾 N 日 */
const grid = computed(() => {
  const d = props.dashboard;
  const n = d.dates.length;
  const start = Math.max(0, n - windowSize.value);
  const dates = d.dates.slice(start);
  const rows = d.categories.map(c => {
    const s = d.series[c.id];
    const cells = dates.map((_, k) => {
      const z =
        typeof s?.z?.[start + k] === "number"
          ? (s.z[start + k] as number)
          : null;
      return { idx: start + k, z, level: zLevel(z) };
    });
    return { id: c.id, name: c.name, isWatch: !!c.is_watch, cells };
  });
  return { dates, rows, start };
});
</script>

<template>
  <div class="nt-anomaly">
    <CardBlock>
      <SectionHeader
        title="当日异动榜"
        info="类别 z 达到 3σ 及以上（|z|≥3）才上榜。无类别触发即市场处于正常波动区间。"
      />
      <div v-if="dayAnomalies.length" class="nt-anom-list">
        <div class="nt-anom-row nt-anom-row--head">
          <span>类别</span><span>方向</span><span>类别 z</span>
          <span>当日净申购(亿)</span><span>成交放大</span><span>共振</span>
        </div>
        <div v-for="r in dayAnomalies" :key="r.id" class="nt-anom-row">
          <span class="nt-anom-name"
            >{{ r.name }}<em v-if="r.isWatch">观察</em></span
          >
          <span :class="r.z! >= 0 ? 'is-buy' : 'is-sell'">{{
            r.z! >= 0 ? "申购" : "赎回"
          }}</span>
          <span class="num">{{ (r.z! > 0 ? "+" : "") + r.z!.toFixed(2) }}</span>
          <span
            class="num"
            :class="
              r.inflow == null ? '' : r.inflow >= 0 ? 'is-buy' : 'is-sell'
            "
            >{{ fmtSigned(r.inflow, 1) }}</span
          >
          <span class="num">{{
            r.vol == null ? "—" : r.vol.toFixed(2) + "×"
          }}</span>
          <span>{{ r.resonance || "—" }}</span>
        </div>
      </div>
      <p v-else class="nt-anom-empty">
        最新交易日（{{ dashboard.latest_day }}）无类别触发
        3σ，市场处于正常波动区间。
      </p>
    </CardBlock>

    <CardBlock>
      <SectionHeader title="全历史信号热力图">
        <template #action>
          <div class="nt-heat-tabs">
            <button
              v-for="w in WINDOWS"
              :key="w.value"
              type="button"
              :class="{ 'is-active': windowSize === w.value }"
              @click="windowSize = w.value"
            >
              {{ w.label }}
            </button>
          </div>
        </template>
      </SectionHeader>
      <p class="nt-heat-hint">
        颜色越深表示越极端；红框为当前回放日，点击任意格可回放该交易日。
      </p>
      <div class="nt-heat-scroll">
        <div
          class="nt-heat-grid"
          :style="{
            gridTemplateColumns: `72px repeat(${grid.dates.length}, minmax(3px, 1fr))`
          }"
        >
          <span />
          <span
            v-for="(d, k) in grid.dates"
            :key="'h' + d"
            class="nt-heat-col"
            :class="{ 'is-active': grid.start + k === dayIdx }"
          >
            <i
              v-if="isAxisTick(k, grid.dates.length)"
              class="nt-heat-col__label"
              :class="{ 'is-last': k === grid.dates.length - 1 }"
              >{{ d.slice(5) }}</i
            >
          </span>
          <template v-for="row in grid.rows" :key="row.id">
            <span class="nt-heat-label">{{ row.name }}</span>
            <span
              v-for="cell in row.cells"
              :key="cell.idx"
              class="nt-heat-cell"
              :class="{ 'is-active': cell.idx === dayIdx }"
              :style="cellStyle(cell.z)"
              role="button"
              tabindex="-1"
              :aria-label="`${grid.dates[cell.idx - grid.start]} ${row.name}: ${levelText(cell.z)}`"
              :title="`${grid.dates[cell.idx - grid.start]} ${row.name}: ${levelText(cell.z)}`"
              @click="emit('pick', cell.idx)"
              @keydown.enter="emit('pick', cell.idx)"
              @keydown.space.prevent="emit('pick', cell.idx)"
            />
          </template>
        </div>
      </div>
      <div class="nt-heat-legend">
        <span>强赎回</span><i class="g is-sell-3" /><i class="g is-sell-2" /><i
          class="g is-sell-1"
        />
        <span>中性</span><i class="g is-neutral" /> <i class="g is-buy-1" /><i
          class="g is-buy-2"
        /><i class="g is-buy-3" /><span>强申购</span>
      </div>
    </CardBlock>
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.nt-anomaly {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.nt-anom-list {
  margin-top: 8px;
  font-size: var(--text-small);
}

.nt-anom-row {
  display: grid;
  grid-template-columns: 1.2fr 0.6fr 0.8fr 1.1fr 0.9fr 0.8fr;
  gap: 8px;
  align-items: center;
  padding: 8px 6px;
  border-bottom: 1px solid var(--border-light);

  @include bp.below("md") {
    grid-template-columns: 1fr 0.6fr 0.8fr;
  }
}

.nt-anom-row--head {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-anom-name em {
  margin-left: 4px;
  font-size: var(--text-label);
  font-style: normal;
  color: var(--text-tertiary);
}

.num {
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.is-buy {
  color: var(--color-rise-ink);
}

.is-sell {
  color: var(--color-fall-ink);
}

.nt-anom-empty {
  padding: 16px;
  margin: 16px 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary);
  text-align: center;
  background: var(--bg-soft);
  border-radius: var(--radius-md);
}

.nt-heat-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.nt-heat-tabs button {
  padding: 3px 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);

  &.is-active {
    color: var(--brand-700, #e34f38);
    border-color: var(--brand-700, #e34f38);
  }
}

.nt-heat-hint {
  margin: 8px 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary);
}

.nt-heat-scroll {
  padding-bottom: 6px;
  overflow-x: auto;
}

.nt-heat-grid {
  display: grid;
  gap: 1px;
  align-items: center;
  width: 100%;
  min-width: max-content;
}

.nt-heat-col {
  position: relative;
  height: 32px;

  &.is-active .nt-heat-col__label {
    font-weight: 500;
    color: var(--brand-700, #e34f38);
  }
}

/** 稀疏刻度：文字可以溢出窄列，但绝不参与列宽计算，避免把格子挤扁。 */
.nt-heat-col__label {
  position: absolute;
  bottom: 2px;
  left: 50%;
  font-size: var(--text-label);
  font-style: normal;
  line-height: 1;
  color: var(--text-tertiary);
  white-space: nowrap;
  transform: translateX(-50%);

  /** 末列刻度右对齐，否则居中会被容器右边缘裁掉一半。 */
  &.is-last {
    right: 0;
    left: auto;
    transform: none;
  }
}

.nt-heat-label {
  padding-right: 6px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  white-space: nowrap;
}

.nt-heat-cell {
  width: 100%;
  height: 18px;
  cursor: pointer;
  border-radius: 1px;

  &.is-active {
    outline: 1.5px solid var(--brand-700, #e34f38);
    outline-offset: 1px;
  }
}

.nt-heat-legend {
  display: flex;
  gap: 4px;
  align-items: center;
  margin-top: 10px;
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.g {
  display: inline-block;
  width: 12px;
  height: 10px;
  border-radius: 2px;
}

.g.is-buy-1 {
  background: rgb(227 79 56 / 35%);
}

.g.is-buy-2 {
  background: rgb(227 79 56 / 60%);
}

.g.is-buy-3 {
  background: rgb(227 79 56 / 85%);
}

.g.is-sell-1 {
  background: rgb(22 160 106 / 35%);
}

.g.is-sell-2 {
  background: rgb(22 160 106 / 60%);
}

.g.is-sell-3 {
  background: rgb(22 160 106 / 85%);
}

.g.is-neutral {
  background: var(--border-light);
}
</style>
