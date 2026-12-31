<!--
  经理详情页「在管产品指标矩阵 + 代表作自持 + 职业生涯时间轴」（P6-3 #4196 / P7 #4197）。
  与经理深度报告 P6-2/P7 事实层同源，A/C 独立代码列示不合并；
  职业生涯时间轴与跨公司段复用 manager_career_service，不把在管任期冒充完整职业生涯。

  ## 空块不渲染（2026-12-30）

  三块里没有数据的那块整块消失，三块全空时整节消失。此前每块各写一行「暂无…」，
  实测有经理的页面连出三行灰字，其中一行还是后端枚举 `no_stint_record` 原文——
  后端 `reason` 是服务层契约，不是给用户读的；空块既不渲染，它也就没有出口。
  依据 design.md「一个数据只有一个可用入口 · 空阶段不渲染」。

  ## 职业生涯任职段 = CareerTimeline（2026-12-31）

  原来每段是一块左侧 4px 彩条 + 下方三行断点灰字，看不出时间先后、断点夹在哪两段
  之间，彩条颜色还不带含义。现改为竖向时间线，与深度报告共用一个组件
  （`views/manager/components/CareerTimeline.vue`），本文件只留标题与节距。
-->
<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import CareerTimeline from "@/views/manager/components/CareerTimeline.vue";
import type { ManagerEvidenceReuseResult } from "@/api/products/fundEvidence";
import {
  fmt,
  pct,
  tone
} from "@/views/manager/composables/useManagerReportEvidence";

const props = defineProps<{
  evidence: ManagerEvidenceReuseResult | null;
}>();

const rows = computed(() => props.evidence?.product_matrix?.rows ?? []);
const holding = computed(() => props.evidence?.representative_holding ?? null);
const careerSegments = computed(
  () => props.evidence?.career_timeline?.segments ?? []
);
const careerGaps = computed(() => props.evidence?.career_timeline?.gaps ?? []);
const stability = computed(() => props.evidence?.cross_company ?? null);

/** 三块至少一块有内容才渲染整节 */
const hasContent = computed(
  () =>
    rows.value.length > 0 ||
    holding.value !== null ||
    careerSegments.value.length > 0
);

/** 矩阵口径（含「A/C 份额不合并」）读后端 basis，前端不另写一份 */
const matrixBasis = computed(() => props.evidence?.product_matrix?.basis ?? "");

/** 自持区间文案：区间自带单位时不重复贴单位 */
const holdingText = computed(() => {
  const h = holding.value;
  if (!h) return "";
  return h.unit && !h.range_text.includes(h.unit)
    ? `${h.range_text}${h.unit}`
    : h.range_text;
});
</script>

<template>
  <section v-if="evidence && hasContent" class="mgr-evidence">
    <template v-if="rows.length">
      <div class="mgr-evidence__head">
        <h4 class="mgr-section__subtitle mgr-evidence__title">
          在管产品指标矩阵
        </h4>
        <BasisTip :text="matrixBasis" aria-label="在管产品指标矩阵口径说明" />
      </div>
      <div class="mgr-evidence__scroll">
        <table class="detail-table detail-table--fixed mgr-evidence__table">
          <thead>
            <tr>
              <th>基金</th>
              <th class="detail-table__num">任期年化</th>
              <th class="detail-table__num">最大回撤</th>
              <th class="detail-table__num">规模(亿)</th>
              <th class="detail-table__num">机构占比</th>
              <th>经理自持区间</th>
              <th class="detail-table__num">年化费率</th>
              <th class="detail-table__num">同类分位</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in rows"
              :key="row.fund_code"
              :title="row.reason || undefined"
            >
              <td>
                {{ row.fund_name || row.fund_code }}
                <span class="mgr-evidence__code">{{ row.fund_code }}</span>
              </td>
              <td
                class="detail-table__num"
                :class="tone(row.tenure_annual_return)"
              >
                {{ pct(row.tenure_annual_return) }}
              </td>
              <td class="detail-table__num">
                {{ pct(row.max_drawdown) }}
              </td>
              <td class="detail-table__num">
                {{ fmt(row.net_assets_yi, 2) }}
              </td>
              <td class="detail-table__num">
                {{ pct(row.institution_ratio) }}
              </td>
              <td>{{ row.manager_holding_range || "—" }}</td>
              <td class="detail-table__num">
                {{ pct(row.total_operating_fee_pct) }}
              </td>
              <td class="detail-table__num">
                {{
                  row.peer_return_percentile === null
                    ? "—"
                    : `${fmt(row.peer_return_percentile, 0)}%`
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- 自持区间：数字在前，口径（按区间披露、不折算占比）进标题旁问号 -->
    <p v-if="holding" class="mgr-evidence__holding">
      代表作自持<span v-if="holding.period">（{{ holding.period }}）</span>
      <strong>{{ holdingText }}</strong>
      <BasisTip
        text="定期报告按区间披露，不折算精确占比"
        aria-label="代表作自持口径说明"
      />
    </p>

    <div v-if="careerSegments.length" class="mgr-evidence__career">
      <h4 class="mgr-section__subtitle mgr-evidence__title">职业生涯任职段</h4>
      <!-- 竖向时间线：段与空档落在同一根轴上（与深度报告共用一个组件） -->
      <CareerTimeline
        :segments="careerSegments"
        :gaps="careerGaps"
        :stability="stability"
      />
    </div>
  </section>
</template>

<style lang="scss" scoped>
@use "./mgr-base";

/* 与「任职基金」「前十大重仓」同一区块节奏（design.md Spacing：大块 32px）。
   此前本节没有上边距，标题零间距贴在上一张表的表尾上。 */
.mgr-evidence {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-loose);
}

.mgr-evidence__head {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
}

.mgr-evidence__title {
  margin: 0;
}

.mgr-evidence__scroll {
  overflow-x: auto;
}

.mgr-evidence__table td.is-up {
  color: var(--color-rise-ink);
}

.mgr-evidence__table td.is-down {
  color: var(--color-fall-ink);
}

.mgr-evidence__code {
  margin-left: var(--space-1);
  color: var(--text-tertiary-ink);
}

.mgr-evidence__holding {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  align-items: center;
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);

  strong {
    font-weight: 600;
    color: var(--text-primary);
  }
}

/* 职业生涯是另一组信息，与上方矩阵 / 自持拉开一档。
   段 / 空档 / 收尾的画法全在 CareerTimeline.vue——这里只管节距与标题，
   不再有 .mgr-evidence__band：那套 4px 彩色竖条按序号轮换颜色、不带含义。 */
.mgr-evidence__career {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-3);
}
</style>
