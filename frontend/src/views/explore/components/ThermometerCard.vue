<!-- frontend/src/views/explore/components/ThermometerCard.vue -->
<!-- 单个温度计卡：值 + 五档 + 迷你走势 + 与我有关系的产品数。 -->
<template>
  <CardBlock
    class="thermo"
    :class="[`thermo--${tone}`, { 'thermo--dim': dimmed }]"
    @mouseenter="emit('hover', card.group)"
    @mouseleave="emit('hover', null)"
  >
    <button
      type="button"
      class="thermo__head"
      :aria-expanded="expanded"
      @click="emit('toggle', card.key)"
    >
      <span class="thermo__name">{{ card.name }}</span>
      <!-- 组角标只出现在组首卡（#3586）：单栅格不再按组切断，组边界只剩这一处文字提示 -->
      <span v-if="groupLabel" class="thermo__group">{{ groupLabel }}</span>
    </button>

    <div class="thermo__value-row">
      <span class="thermo__value">{{ valueText(card) }}</span>
      <span v-if="card.value !== null" class="thermo__unit">{{
        card.unit
      }}</span>
      <!-- zone_scheme=none：语义未实证（如 PH/TF），不贴档，只显示裸值 -->
      <!-- 无值（value=null）连档位一起省掉：值位已有「—」，再并一个「暂无数据」
           是两个空态词打架，且会让无数据的卡带上温度色（toneOf → none） -->
      <TemperatureLevelBadge
        v-if="card.value !== null && card.zone_scheme !== 'none'"
        :tone="badgeTone"
        :label="card.level"
        size="sm"
      />
      <span v-else-if="card.zone_scheme === 'none'" class="thermo__no-zone"
        >不解读</span
      >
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

    <div
      class="thermo__bound"
      :class="{ 'is-empty': !card.bound.count }"
      :title="boundTitle"
    >
      <template v-if="card.bound.count">
        <span class="thermo__bound-meta"
          >相关产品 {{ card.bound.count }}
          <span v-if="card.bound.holding_count"
            >（持仓 {{ card.bound.holding_count }}）</span
          ></span
        >
        <span class="thermo__bound-name"
          >· {{ boundNamesText(card.bound.count, card.bound.names) }}</span
        >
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
  boundNamesText,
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
  /** 组名：仅组首卡有值，其余为空串（空串不渲染角标，避免一屏重复 3 次「大盘」） */
  groupLabel?: string;
  /** 悬停他组时的淡化态：让当前组在视野里成块出现 */
  dimmed?: boolean;
}>();

const emit = defineEmits<{
  toggle: [key: string];
  hover: [group: string | null];
}>();

const tone = computed(() => toneOf(props.card));
/** 徽章仍只认 low/mid/high：无值时徽章整个不渲染，这里的窄化只为满足类型 */
const badgeTone = computed(() => (tone.value === "none" ? "mid" : tone.value));
/** 截断文案的全文兜底：后端最多给 3 只名，总数用 count，超出部分用省略号暗示 */
const boundTitle = computed(() => {
  const names = props.card.bound.names;
  if (!names.length) return "";
  const rest = props.card.bound.count > names.length ? "…" : "";
  return names.join("、") + rest;
});
</script>

<style lang="scss" scoped>
.thermo {
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  padding: 12px 14px;
  border-left: 3px solid var(--temp-mid);
  transition: opacity 0.12s ease;
}

/* 悬停某组时，异组卡淡化——分组信息交给交互，而不是版式留白（#3586） */
.thermo--dim {
  opacity: 0.4;
}

.thermo--low {
  border-left-color: var(--temp-low);
}

.thermo--high {
  border-left-color: var(--temp-high);
}

/* 无值：不参与温度语义，回到中性边框（与 CardBlock 同色） */
.thermo--none {
  border-left-color: var(--border-light);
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

/* 组角标：中性胶囊，不上组色——颜色通道已交给左条的温度语义，
   第二套色相会稀释「红=热 / 绿=冷」的读法。 */
.thermo__group {
  flex: 0 0 auto;
  padding: 1px 6px;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  white-space: nowrap;
  background: var(--bg-soft);
  border-radius: 4px;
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

/* 三列指标（#3585）：此前 dt 与 dd 同行横排，220px 卡宽下每组只剩 ~50px，
   「区间 / 历史分位 / 近30日」被压成竖排单字换行。改为「标签在上、值在下」的
   自适应栅格：宽卡 3 列、窄卡自动落 2 列，任何宽度都不会把汉字拆行。 */
.thermo__meta {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(64px, 1fr));
  gap: 8px;
  font-size: var(--text-label);
  color: var(--text-secondary);

  div {
    display: flex;
    flex-direction: column;
    gap: 2px;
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

/* 产品行（#3585 矩阵改版后续）：此前直接把基金全名 `names.join("、")` 铺进 250px 卡内，
   单只 26 字能撑到 3 行，同排卡片被其中一张顶高。改为「计数 + 首只名」，
   名字单行省略、全文进 title；整行保持一行，卡高才可预测。 */
.thermo__bound {
  display: flex;
  gap: 4px;
  align-items: baseline;
  margin-top: auto;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);

  &.is-empty {
    opacity: 0.7;
  }
}

.thermo__bound-meta {
  flex: 0 0 auto;
}

.thermo__bound-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
