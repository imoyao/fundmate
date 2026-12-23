<!--
  基金体检 ②「基准偏离三层」段（#1941 四段 IA 修订）。

  回答「与基准差在哪一层」：仓位、CR10 两层共用一个**双条 + 0 起点标尺**几何
  （本基金 / 基准参考，两条同轨同刻度才有可比性）；第三层（超额与稳定性）用 3 格 KPI。
  口径（「类别代理基准 / 类别中枢近似」）收进问号，不进正文。
-->
<template>
  <div class="deviation-panel">
    <p v-if="!block.available" class="deviation-panel__hint">
      {{ block.reason ?? "基准偏离暂不可用" }}
    </p>
    <template v-else>
      <p class="deviation-panel__bench">
        类别代理基准
        <span class="deviation-panel__bench-name">
          {{ block.benchmark.name ?? "—" }}
        </span>
        <BasisTip
          v-if="benchBasis"
          :text="benchBasis"
          aria-label="基准与合同基准原文口径说明"
        />
      </p>

      <section
        v-for="bar in bars"
        :key="bar.key"
        class="deviation-panel__layer"
      >
        <header class="deviation-panel__layer-head">
          <h3 class="deviation-panel__layer-title">{{ bar.title }}</h3>
          <BasisTip
            :text="bar.basisNote"
            :aria-label="`${bar.title}口径说明`"
          />
          <span v-if="bar.available" class="deviation-panel__delta">
            {{ bar.deviationText }}
          </span>
        </header>

        <p v-if="!bar.available" class="deviation-panel__hint">
          {{ bar.reason ?? "该层暂不可算" }}
        </p>
        <template v-else>
          <div class="deviation-panel__bar-lines">
            <div class="deviation-panel__bar-line">
              <span class="deviation-panel__bar-label">本基金</span>
              <span class="deviation-panel__track">
                <span
                  class="deviation-panel__fill"
                  :style="{ width: `${bar.fundWidthPct}%` }"
                />
                <!-- 参考线：把「基准参考」的位置画在本基金条上，差值一眼可见 -->
                <span
                  class="deviation-panel__marker"
                  :style="{ left: `${bar.refMarkerPct}%` }"
                  aria-hidden="true"
                />
              </span>
              <span class="deviation-panel__bar-value">{{ bar.fundText }}</span>
            </div>
            <div class="deviation-panel__bar-line">
              <span class="deviation-panel__bar-label">基准参考</span>
              <span class="deviation-panel__track">
                <span
                  class="deviation-panel__fill is-ref"
                  :style="{ width: `${bar.refWidthPct}%` }"
                />
              </span>
              <span class="deviation-panel__bar-value">{{ bar.refText }}</span>
            </div>
          </div>
          <p v-if="bar.verdict" class="deviation-panel__verdict">
            {{ bar.verdict }}
          </p>
        </template>
      </section>

      <section class="deviation-panel__layer">
        <header class="deviation-panel__layer-head">
          <h3 class="deviation-panel__layer-title">超额与稳定性</h3>
          <BasisTip
            :text="tracking.basisNote"
            aria-label="超额与稳定性口径说明"
          />
        </header>
        <dl v-if="tracking.available" class="deviation-panel__kpis">
          <div
            v-for="kpi in tracking.kpis"
            :key="kpi.key"
            class="deviation-panel__kpi"
          >
            <dt class="deviation-panel__kpi-label">{{ kpi.label }}</dt>
            <dd class="deviation-panel__kpi-value">{{ kpi.value }}</dd>
          </div>
        </dl>
        <p v-else class="deviation-panel__hint">
          {{ tracking.reason ?? "该层暂不可算" }}
        </p>
        <p v-if="tracking.available" class="deviation-panel__meta">
          区间累计超额 {{ tracking.intervalExcessText }}
        </p>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { FundDiagnosisBenchmark } from "@/api/products";
import BasisTip from "@/components/BasisTip/index.vue";
import {
  benchmarkBarViews,
  trackingLayerView,
  type FundDiagnosisSource
} from "../diagnosisModel";

defineOptions({ name: "DiagnosisDeviationPanel" });

const props = defineProps<{
  block: FundDiagnosisBenchmark;
  /** 整个诊断结果：tracking 层的 KPI 与 caveats 从这里取 */
  source: FundDiagnosisSource;
}>();

const bars = computed(() => benchmarkBarViews(props.source));
const tracking = computed(() => trackingLayerView(props.source));

/** 合同基准原文 + 匹配来源进问号（design.md「口径说明放哪儿」） */
const benchBasis = computed(() => {
  const bench = props.block.benchmark;
  const parts: string[] = [];
  if (bench.matched_by)
    parts.push(`按「${bench.matched_by}」匹配的类别代理基准。`);
  if (bench.contract_text) {
    parts.push(
      `基金合同基准原文：${bench.contract_text}（仅展示，不做文本解析：合同写法差异大，解析不可靠）`
    );
  }
  return parts.join("");
});
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.deviation-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.deviation-panel__hint,
.deviation-panel__verdict,
.deviation-panel__meta,
.deviation-panel__bench {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.deviation-panel__bench {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.deviation-panel__bench-name {
  font-weight: 600;
  color: var(--text-secondary);
}

.deviation-panel__layer {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}

.deviation-panel__layer-head {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
}

.deviation-panel__layer-title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

.deviation-panel__delta {
  margin-left: auto;
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.deviation-panel__bar-lines {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.deviation-panel__bar-line {
  display: grid;
  grid-template-columns: 56px 1fr 68px;
  gap: var(--space-2);
  align-items: center;
}

.deviation-panel__bar-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 0 起点标尺：两条共用同一宽度（同轨同刻度），本基金 = 品牌色，参考 = 中性灰 */
.deviation-panel__track {
  position: relative;
  height: 10px;
  overflow: hidden;
  background: var(--bg-soft);
  border-radius: 5px;
}

.deviation-panel__fill {
  display: block;
  height: 100%;
  background: var(--brand-400);
  border-radius: 5px;
}

.deviation-panel__fill.is-ref {
  background: var(--color-info);
}

/* 参考线：基准参考在本基金条上的落点（轨道 overflow:hidden 会裁掉 2px 右缘，
   故用 inset 内缩的竖线而不是外扩刻度） */
.deviation-panel__marker {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  background: var(--text-primary);
  border-radius: 1px;
  transform: translateX(-1px);
}

.deviation-panel__bar-value {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  text-align: right;
}

.deviation-panel__kpis {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
  margin: 0;
}

.deviation-panel__kpi {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.deviation-panel__kpi-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.deviation-panel__kpi-value {
  margin: 0;
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

@include bp.above("md") {
  .deviation-panel__bar-line {
    grid-template-columns: 72px 1fr 80px;
  }
}
</style>
