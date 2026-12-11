<!-- frontend/src/views/explore/components/ThermometerDetail.vue -->
<!-- 展开面板：指标口径 + 红利专属「区间历史测算」 + 产品判定依据。 -->
<template>
  <CardBlock class="matrix-detail">
    <div class="matrix-detail__head">
      <h3 class="matrix-detail__title">{{ card.name }} · {{ card.level }}</h3>
      <span v-if="card.as_of" class="matrix-detail__date">
        数据 {{ card.as_of }}
      </span>
    </div>

    <p class="matrix-detail__desc">{{ card.description }}</p>
    <p class="matrix-detail__signal">{{ card.signal }}</p>

    <div v-if="breakdownRows.length" class="matrix-detail__breakdown">
      <div v-for="row in breakdownRows" :key="row.field" class="breakdown-item">
        <span class="breakdown-item__label">{{ row.label }}</span>
        <span class="breakdown-item__value">{{ row.value ?? "—" }}</span>
      </div>
    </div>

    <table v-if="card.extra.backtest?.length" class="matrix-detail__table">
      <caption>
        历史同档位测算（上游口径，仅作参考，不构成投资建议）
      </caption>
      <thead>
        <tr>
          <th scope="col">持有期</th>
          <th scope="col">平均收益</th>
          <th scope="col">胜率</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in card.extra.backtest" :key="row.period">
          <th scope="row">{{ row.period_label || row.period }}</th>
          <td>{{ row.avg_return }}%</td>
          <td>{{ row.win_rate }}%</td>
        </tr>
      </tbody>
    </table>

    <p v-if="card.extra.zone_note" class="matrix-detail__note">
      {{ card.extra.zone_note }}
    </p>

    <div v-if="products.length" class="matrix-detail__products">
      <span class="matrix-detail__products-title">判定依据</span>
      <ul>
        <li v-for="product in products" :key="product.symbol">
          {{ product.name }} · {{ product.reason }}
          <span v-if="product.needs_review" class="review-flag">待确认</span>
        </li>
      </ul>
    </div>
  </CardBlock>
</template>

<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import type { BoundProduct, ThermometerCard } from "@/api/thermometers";

const BREAKDOWN_LABELS: Record<string, string> = {
  valuation: "估值",
  crowding: "拥挤度",
  sentiment: "情绪"
};

const props = defineProps<{
  card: ThermometerCard;
  products: BoundProduct[];
}>();

/** 三维分解按上游字段顺序展示；缺值的维度照样列出（显示「—」），
 *  因为「上游没给这一维」与「这一维是 0」是两件事。 */
const breakdownRows = computed(() =>
  Object.entries(props.card.extra.breakdown || {}).map(([field, value]) => ({
    field,
    label: BREAKDOWN_LABELS[field] || field,
    value
  }))
);
</script>

<style lang="scss" scoped>
.matrix-detail {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.matrix-detail__head {
  display: flex;
  gap: 8px;
  align-items: baseline;
  justify-content: space-between;
}

.matrix-detail__title {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.matrix-detail__date {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.matrix-detail__desc,
.matrix-detail__signal,
.matrix-detail__note {
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-secondary);
}

.matrix-detail__breakdown {
  display: flex;
  gap: 16px;
}

.breakdown-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.breakdown-item__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.breakdown-item__value {
  font-family: var(--font-mono);
  font-size: var(--text-body);
  color: var(--text-primary);
}

.matrix-detail__table {
  width: 100%;
  max-width: 420px;
  font-size: var(--text-label);
  border-collapse: collapse;

  caption {
    margin-bottom: 6px;
    font-size: var(--text-label);
    color: var(--text-secondary);
    text-align: left;
  }

  th,
  td {
    padding: 4px 0;
    font-variant-numeric: tabular-nums;
    text-align: right;
  }

  th[scope="row"],
  thead th:first-child {
    font-weight: 400;
    color: var(--text-secondary);
    text-align: left;
  }

  thead th {
    font-weight: 600;
    color: var(--text-primary);
  }

  td {
    color: var(--text-primary);
  }

  tbody tr + tr th,
  tbody tr + tr td {
    border-top: 1px solid var(--border-light);
  }
}

.matrix-detail__products {
  font-size: var(--text-label);
  color: var(--text-secondary);

  ul {
    padding-left: 18px;
    margin: 4px 0 0;
  }
}

.matrix-detail__products-title {
  color: var(--text-primary);
}

.review-flag {
  margin-left: 6px;
  color: var(--color-warning-ink);
}
</style>
