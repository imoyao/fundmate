<!--
  基金详情页「持有人与利润」模块（P6-3 #4196）。

  与 `ProductProfitPanel.vue`（用户账户累计已实现盈亏）明确区分口径：
  本模块是基金层面公开披露事实（定期报告正文与 F10 持有人结构），
  不计算账户收益、不引入买卖口吻；缺失字段显式留空 + reason，不填 0、不估算。
  与经理深度报告共用后端 `services/product/product_evidence.build_fund_holder_profit` 单一真相源。
-->
<script setup lang="ts">
import { toRef } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { useHolderProfit } from "../composables/useHolderProfit";

const props = defineProps<{ symbol: string }>();

// 状态与派生全部收进 composable（2026-12-31 拆分：本文件越过 400 行门禁线，
// 首选抽 composable，别删注释凑数）。
const { loading, failed, data, blocks, kpis, trend, completeness, basisNotes } =
  useHolderProfit({ symbol: toRef(props, "symbol") });
</script>

<template>
  <CardBlock class="holder-profit-section">
    <SectionHeader title="持有人与利润" />

    <p v-if="loading" class="holder-profit-section__hint">
      正在读取定期报告持有人与利润数据…
    </p>
    <p v-else-if="failed" class="holder-profit-section__hint">
      定期报告数据暂时取不到，请稍后重试。
    </p>
    <p v-else-if="!data || !data.available" class="holder-profit-section__hint">
      {{ data?.reason || "本地暂无该基金的定期报告持有人与利润扩展指标。" }}
    </p>

    <template v-else>
      <div class="holder-profit-section__meta">
        <span>报告期：{{ data.period || "—" }}</span>
        <span v-if="completeness">
          证据完备度：{{ completeness.covered }} /
          {{ completeness.total }}（仅表示数据覆盖，非投资评分）
        </span>
      </div>

      <!-- 2026-12-31 改版：单色进度条升级为机构/个人堆叠条（占位即占比，
           个人段 = retail_ratio），段内标数值，右侧数值列取消 -->
      <div v-if="trend.length" class="holder-profit-section__trend">
        <div class="holder-profit-section__trend-title">
          机构与个人持有占比（占总份额 %）
        </div>
        <div
          v-for="row in trend"
          :key="row.period"
          class="holder-profit-section__trend-row"
        >
          <span class="holder-profit-section__trend-period">{{
            row.period
          }}</span>
          <div class="holder-profit-section__track">
            <div
              class="holder-profit-section__bar"
              :style="{ width: row.width }"
            >
              <span
                v-if="row.institution_ratio !== null"
                class="holder-profit-section__seg-label"
              >
                {{ row.institution_ratio.toFixed(1) }}%
              </span>
            </div>
            <div class="holder-profit-section__bar-rest">
              <span
                v-if="row.retail_ratio !== null"
                class="holder-profit-section__seg-label"
              >
                {{ row.retail_ratio.toFixed(1) }}%
              </span>
              <span v-else class="holder-profit-section__seg-label">
                机构占比未披露
              </span>
            </div>
          </div>
        </div>
        <div class="holder-profit-section__legend" aria-hidden="true">
          <span class="holder-profit-section__legend-item">
            <span
              class="holder-profit-section__swatch holder-profit-section__swatch--inst"
            />
            机构持有
          </span>
          <span class="holder-profit-section__legend-item">
            <span
              class="holder-profit-section__swatch holder-profit-section__swatch--rest"
            />
            个人持有
          </span>
        </div>
      </div>

      <!-- 首屏 KPI 卡：六个最值得先看的数字（2026-12-31 改版） -->
      <div v-if="kpis.length" class="holder-profit-section__kpis">
        <div
          v-for="card in kpis"
          :key="card.label"
          class="holder-profit-section__kpi"
          :title="card.hint || undefined"
        >
          <p class="holder-profit-section__kpi-label">{{ card.label }}</p>
          <p class="holder-profit-section__kpi-value" :class="card.tone">
            {{ card.value }}
          </p>
        </div>
      </div>

      <div class="holder-profit-section__grid">
        <section
          v-for="block in blocks"
          :key="block.key"
          class="holder-profit-section__block"
        >
          <h3 class="holder-profit-section__block-title">{{ block.title }}</h3>
          <dl class="holder-profit-section__facts">
            <div
              v-for="row in block.rows"
              :key="row.label"
              class="holder-profit-section__fact"
            >
              <dt>{{ row.label }}</dt>
              <dd :class="row.tone" :title="row.hint || undefined">
                {{ row.value }}
              </dd>
            </div>
          </dl>
        </section>
      </div>

      <details class="holder-profit-section__basis">
        <summary>口径说明（点击展开）</summary>
        <p
          v-for="note in basisNotes"
          :key="note"
          class="holder-profit-section__note"
        >
          {{ note }}
        </p>
        <p
          v-if="completeness?.missing?.length"
          class="holder-profit-section__note"
        >
          未披露项：{{
            completeness.missing.join(" / ")
          }}；缺失字段保持为空，不以 0 或估算值回填。
        </p>
        <BasisTip
          class="holder-profit-section__basis-tip"
          :text="data.account_caliber_note"
          aria-label="口径区分说明"
        />
      </details>
    </template>
  </CardBlock>
</template>

<style scoped>
.holder-profit-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.holder-profit-section__hint,
.holder-profit-section__note {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holder-profit-section__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holder-profit-section__trend {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.holder-profit-section__trend-title,
.holder-profit-section__block-title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.holder-profit-section__trend-row {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.holder-profit-section__trend-period {
  color: var(--text-tertiary-ink);
}

/* 堆叠条：机构段（品牌色）+ 个人段（浅底），占位即占比，段内标数值 */
.holder-profit-section__track {
  display: flex;
  height: 16px;
  overflow: hidden;
  background: var(--bg-subtle);
  border-radius: 4px;
}

.holder-profit-section__bar {
  display: flex;
  align-items: center;
  min-width: 0;
  height: 100%;
  overflow: hidden;
  background: var(--brand-500);
}

.holder-profit-section__bar-rest {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: flex-end;
  min-width: 0;
  overflow: hidden;
}

.holder-profit-section__seg-label {
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
  white-space: nowrap;
}

.holder-profit-section__legend {
  display: flex;
  gap: var(--space-4);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holder-profit-section__legend-item {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.holder-profit-section__swatch {
  width: 10px;
  height: 10px;
  border-radius: 2px;
}

.holder-profit-section__swatch--inst {
  background: var(--brand-500);
}

.holder-profit-section__swatch--rest {
  background: var(--bg-subtle);
  border: 1px solid var(--border-light);
}

/* 首屏 KPI 卡 */
.holder-profit-section__kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-3);
}

.holder-profit-section__kpi {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.holder-profit-section__kpi-label {
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.holder-profit-section__kpi-value {
  margin: 0;
  font-family: var(--font-number, monospace);
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.holder-profit-section__kpi-value.is-up {
  color: var(--color-rise-ink);
}

.holder-profit-section__kpi-value.is-down {
  color: var(--color-fall-ink);
}

.holder-profit-section__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--space-4);
}

.holder-profit-section__block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.holder-profit-section__facts {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
}

.holder-profit-section__fact {
  display: flex;
  gap: var(--space-3);
  justify-content: space-between;
  font-size: var(--text-label);
}

.holder-profit-section__fact dt {
  color: var(--text-tertiary-ink);
}

.holder-profit-section__fact dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
  text-align: right;
}

.holder-profit-section__fact dd.is-up {
  color: var(--color-rise-ink);
}

.holder-profit-section__fact dd.is-down {
  color: var(--color-fall-ink);
}

.holder-profit-section__basis {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--border-light);
}

.holder-profit-section__basis summary {
  padding-top: var(--space-2);
  cursor: pointer;
}

.holder-profit-section__basis .holder-profit-section__note {
  margin-top: var(--space-2);
  line-height: 1.6;
}

.holder-profit-section__basis-tip {
  align-self: auto;
  margin-top: var(--space-2);
}
</style>
