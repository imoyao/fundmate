<!-- frontend/src/views/explore/components/ThermometerCard.vue -->
<!-- 单个温度计卡：值 + 五档 + 迷你走势 + 与我有关系的产品数。 -->
<template>
  <CardBlock class="thermo" :class="`thermo--${tone}`">
    <button
      type="button"
      class="thermo__head"
      :aria-expanded="expanded"
      @click="emit('toggle', card.key)"
    >
      <span class="thermo__name">{{ card.name }}</span>
      <span class="thermo__group">{{ card.group_name }}</span>
    </button>

    <div class="thermo__value-row">
      <span class="thermo__value">{{ valueText(card) }}</span>
      <span v-if="card.value !== null" class="thermo__unit">{{
        card.unit
      }}</span>
      <!-- zone_scheme=none：语义未实证（如 PH/TF），不贴档，只显示裸值 -->
      <TemperatureLevelBadge
        v-if="card.zone_scheme !== 'none'"
        :tone="tone"
        :label="card.level"
        size="sm"
      />
      <span v-else class="thermo__no-zone">不解读</span>
    </div>

    <!-- 能力声明（#3571）：无历史显示「无历史」而非留一块空白让人以为图坏了；
         有历史但 trend 不足 2 点（如首日 / #3568 前 composite）显示「历史暂不可用」。 -->
    <svg
      v-if="historyDisplayText(card) === null"
      class="thermo__spark"
      viewBox="0 0 100 26"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <polyline :points="sparkPoints(card.trend)" />
    </svg>
    <span v-else class="thermo__history-na">{{
      historyDisplayText(card)
    }}</span>

    <dl class="thermo__meta">
      <div>
        <dt>区间</dt>
        <dd>{{ card.zone_range || "—" }}</dd>
      </div>
      <div>
        <dt>历史分位</dt>
        <dd>{{ percentileText(card) }}</dd>
      </div>
      <div>
        <dt>近30日</dt>
        <dd>{{ deltaText(card.delta_30d) }}</dd>
      </div>
    </dl>

    <div class="thermo__bound" :class="{ 'is-empty': !card.bound.count }">
      <template v-if="card.bound.count">
        相关产品 {{ card.bound.count }}
        <span v-if="card.bound.holding_count">
          （持仓 {{ card.bound.holding_count }}）
        </span>
        · {{ card.bound.names.join("、") }}
      </template>
      <template v-else>未绑定产品</template>
    </div>
  </CardBlock>
</template>

<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import TemperatureLevelBadge from "@/components/TemperatureLevelBadge/index.vue";
import type { ThermometerCard as ThermometerCardData } from "@/api/thermometers";
import {
  deltaText,
  historyDisplayText,
  percentileText,
  sparkPoints,
  toneOf,
  valueText
} from "./thermometerDisplay";

const props = defineProps<{
  card: ThermometerCardData;
  expanded?: boolean;
}>();

const emit = defineEmits<{ toggle: [key: string] }>();

const tone = computed(() => toneOf(props.card));
</script>

<style lang="scss" scoped>
.thermo {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border-left: 3px solid var(--temp-mid);
}

.thermo--low {
  border-left-color: var(--temp-low);
}

.thermo--high {
  border-left-color: var(--temp-high);
}

.thermo__head {
  display: flex;
  gap: 8px;
  align-items: baseline;
  justify-content: space-between;
  padding: 0;
  font: inherit;
  color: inherit;
  text-align: left;
  cursor: pointer;
  background: none;
  border: 0;
}

.thermo__name {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.thermo__group {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.thermo__value-row {
  display: flex;
  gap: 6px;
  align-items: baseline;
}

.thermo__value {
  font-family: var(--font-mono);
  font-size: var(--text-title);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.thermo__unit {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

/* 能力降级的占位与 spark 等高（26px），避免有/无历史切换时卡片高度跳动 */
.thermo__history-na,
.thermo__no-zone {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.thermo__history-na {
  display: flex;
  align-items: center;
  height: 26px;
}

.thermo__spark {
  width: 100%;
  height: 26px;
}

.thermo__spark polyline {
  fill: none;
  stroke: var(--temp-mid);
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}

.thermo--low .thermo__spark polyline {
  stroke: var(--temp-low);
}

.thermo--high .thermo__spark polyline {
  stroke: var(--temp-high);
}

.thermo__meta {
  display: flex;
  gap: 12px;
  font-size: var(--text-label);
  color: var(--text-secondary);

  div {
    display: flex;
    gap: 4px;
  }

  dt {
    color: var(--text-secondary);
    opacity: 0.8;
  }

  dd {
    margin: 0;
    font-variant-numeric: tabular-nums;
    color: var(--text-primary);
  }
}

.thermo__bound {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  overflow-wrap: anywhere;

  &.is-empty {
    opacity: 0.7;
  }
}
</style>
