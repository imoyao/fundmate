<!-- frontend/src/views/explore/components/nationalTeam/NtSummaryCards.vue -->
<script setup lang="ts">
import { computed } from "vue";
import MetricCard from "@/components/MetricCard/index.vue";
import type { NtEtfRow, NtSignal } from "@/types/nationalTeam";
import { fmtSigned } from "./format";

const props = defineProps<{
  rows: NtEtfRow[];
  signal: NtSignal | null;
}>();

const coreCount = computed(
  () => props.rows.filter(r => r.group === "core").length
);
const watchCount = computed(
  () => props.rows.filter(r => r.group === "watch").length
);

/** 今日主动净买入合计（优先按行加总，口径与表格一致） */
const netSum = computed(() => {
  let s = 0;
  let any = false;
  for (const r of props.rows) {
    if (typeof r.netBuyYi === "number" && Number.isFinite(r.netBuyYi)) {
      s += r.netBuyYi;
      any = true;
    }
  }
  return any ? s : null;
});

const netText = computed(() => fmtSigned(netSum.value, 2));
const netColor = computed(() => {
  if (netSum.value == null) return "";
  return netSum.value >= 0 ? "var(--color-rise-ink)" : "var(--color-fall-ink)";
});

const ratioText = computed(() =>
  typeof props.signal?.ratio === "number" ? props.signal.ratio.toFixed(2) : "—"
);

/** 今日净申购最多的标的 */
const strongest = computed<NtEtfRow | null>(() => {
  let best: NtEtfRow | null = null;
  for (const r of props.rows) {
    if (typeof r.netBuyYi !== "number") continue;
    if (!best || (best.netBuyYi ?? -Infinity) < r.netBuyYi) best = r;
  }
  return best;
});
</script>

<template>
  <div class="nt-summary">
    <MetricCard
      title="覆盖标的"
      :value="rows.length"
      unit="只"
      :caption="`核心 ${coreCount} · 观察 ${watchCount}`"
    />
    <MetricCard
      title="今日主动净买入合计"
      :value="netText"
      unit="亿"
      :value-color="netColor"
      :caption="signal?.title || '主动净买入按腾讯外盘−内盘推算'"
    />
    <MetricCard
      title="放量倍数"
      :value="ratioText"
      unit="倍"
      :caption="signal ? `信号：${signal.levelLabel}` : '成交额 / 基线'"
    />
    <MetricCard
      title="最强净申购"
      :value="strongest ? fmtSigned(strongest.netBuyYi, 2) : '—'"
      unit="亿"
      :caption="strongest?.name || '—'"
    />
  </div>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.nt-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;

  @include bp.below("lg") {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  @include bp.below("sm") {
    grid-template-columns: 1fr;
  }
}
</style>
