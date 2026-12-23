<!--
  基金体检 ④「情景分布」段（#1941 四段 IA 修订）。

  回答「历史分布外推的区间和亏损概率」：p5 / p50 / p95 三点标尺 + 亏损概率大数字 +
  参数行；**不画完整直方图**（分布形态不是这一段要回答的问题）。
  caveats 正文只留一句 ≤2 行，其余口径与 age_note 进问号。
-->
<template>
  <div class="scenario-panel">
    <p v-if="!view.available" class="scenario-panel__hint">
      {{ view.reason ?? "情景分布暂不可用" }}
    </p>
    <template v-else>
      <div class="scenario-panel__scale" aria-hidden="true">
        <span class="scenario-panel__scale-track">
          <span
            class="scenario-panel__scale-band"
            :style="{
              left: `${view.p5LeftPct ?? 0}%`,
              width: `${view.spanWidthPct ?? 0}%`
            }"
          />
          <span
            class="scenario-panel__scale-mid"
            :style="{ left: `${view.p50LeftPct ?? 0}%` }"
          />
        </span>
        <span class="scenario-panel__scale-ticks">
          <span class="scenario-panel__tick">p5 {{ view.p5Text }}</span>
          <span class="scenario-panel__tick scenario-panel__tick--mid">
            p50 {{ view.p50Text }}
          </span>
          <span class="scenario-panel__tick">p95 {{ view.p95Text }}</span>
        </span>
      </div>

      <div class="scenario-panel__loss">
        <span class="scenario-panel__loss-label">亏损概率</span>
        <span class="scenario-panel__loss-value">{{
          view.lossProbabilityText
        }}</span>
      </div>

      <p class="scenario-panel__params">{{ view.paramsText }}</p>
      <p v-if="view.caveat" class="scenario-panel__caveat">
        {{ view.caveat }}
        <BasisTip
          v-if="view.caveatTip"
          :text="view.caveatTip"
          aria-label="情景分布其余口径说明"
        />
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import { scenarioBandView, type FundDiagnosisSource } from "../diagnosisModel";

defineOptions({ name: "DiagnosisScenarioPanel" });

const props = defineProps<{ source: FundDiagnosisSource }>();

const view = computed(() => scenarioBandView(props.source));
</script>

<style scoped>
.scenario-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.scenario-panel__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scenario-panel__scale {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.scenario-panel__scale-track {
  position: relative;
  display: block;
  height: 8px;
  background: var(--bg-soft);
  border-radius: 4px;
}

.scenario-panel__scale-band {
  position: absolute;
  top: 0;
  height: 100%;
  background: var(--brand-400);
  border-radius: 4px;
}

.scenario-panel__scale-mid {
  position: absolute;
  top: -2px;
  width: 2px;
  height: 12px;
  background: var(--text-primary);
  border-radius: 1px;
}

.scenario-panel__scale-ticks {
  display: flex;
  justify-content: space-between;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.scenario-panel__tick--mid {
  color: var(--text-secondary);
}

.scenario-panel__loss {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
}

.scenario-panel__loss-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.scenario-panel__loss-value {
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.scenario-panel__params,
.scenario-panel__caveat {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}
</style>
