<!--
  职业生涯时间线（竖向）· 经理详情页与深度报告共用的唯一实现。

  为什么是竖向、为什么断点长在轴上（design.md「职业生涯时间线」，2026-12-31）：
  旧版每个任职段是一块「左侧 4px 彩条」的块，断点另起几行灰字放在下面——
  读不出时间先后，也不知道断点夹在哪两段之间；彩条按序号轮换品牌色 / 涨红 / 跌绿，
  颜色不带任何含义，却会被读成「这段涨、那段跌」。现在：
  - 段与空档落在同一根轴上，自上而下就是时间顺序；
  - 空档是轴上一截虚线 + 一句时长，不重复两侧日期；
  - 颜色只留给收益数字（年化 / 回撤的涨红跌绿），轴、节点、公司名不上色；
  - 无净值段空心节点 +「—」+ 一句原因，口径留在原位。

  行的合并 / 排序 / 去重在 careerTimelineModel.ts（纯函数，有单测）；本组件只负责画。
  两种密度用 `detailed` 切换：深度报告多机构类型、风格与较长说明，排法完全相同。
-->
<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  CareerGap,
  CareerSegment,
  CareerStability
} from "@/api/products/managerCareer";
import {
  pct,
  tone
} from "@/views/manager/composables/useManagerReportEvidence";
import {
  buildCareerTimelineItems,
  GHOST_COMPANY_NAME,
  segmentNote,
  stabilitySummary,
  type CareerTimelineItem
} from "./careerTimelineModel";

defineOptions({ name: "CareerTimeline" });

const props = withDefaults(
  defineProps<{
    segments: CareerSegment[];
    gaps: CareerGap[];
    /** 深度报告密度：多机构类型、风格与较长说明 */
    detailed?: boolean;
    /** 收尾的跨公司稳定性；没有 narrative 时整行不渲染 */
    stability?: CareerStability | null;
    /** 追加到稳定性问号里的口径（如报告页的整体 disclaimer），与 disclaimer 逐句合并 */
    tip?: string;
  }>(),
  { detailed: false, stability: null, tip: "" }
);

const items = computed(() =>
  buildCareerTimelineItems(props.segments, props.gaps, props.detailed)
);

const summary = computed(() =>
  stabilitySummary(props.stability, props.detailed)
);

/** 去掉句末句号再接句：disclaimer 本身以「。」收尾，直接 join 会连出两个句号 */
const trimPeriod = (text: string) => text.trim().replace(/。+$/u, "");

/** 问号里的口径：稳定性免责声明 + 宿主追加的口径，按句相连，空句不进 */
const summaryTip = computed(() =>
  [props.stability?.disclaimer ?? "", props.tip]
    .map(trimPeriod)
    .filter(Boolean)
    .join("。")
);

const rowClass = (item: CareerTimelineItem): Record<string, boolean> => {
  if (item.type === "gap") return { "is-gap": true };
  if (item.type === "ghost") return { "is-hollow": true, "is-ghost": true };
  return {
    "is-hollow": !item.segment.available,
    "is-current": item.segment.is_current || !item.segment.end_date
  };
};

const orgTypeLabel = (type: string) =>
  type === "public_fund" ? "公募" : "非公募 / 未知";

const metricClass = (seg: CareerSegment, value: number | null) =>
  seg.available ? tone(value) : "is-na";

const metricText = (seg: CareerSegment, value: number | null) =>
  seg.available ? pct(value) : "—";

/* 模板里直接写 metricText(item.segment, item.segment.metrics.xxx) 会被 prettier 折成
   六行；两个指标各给一对短入口，读起来也少一层 `item.segment.metrics` 的噪音 */
const returnTone = (seg: CareerSegment) =>
  metricClass(seg, seg.metrics.annualized_return_pct);
const returnText = (seg: CareerSegment) =>
  metricText(seg, seg.metrics.annualized_return_pct);
const drawdownTone = (seg: CareerSegment) =>
  metricClass(seg, seg.metrics.max_drawdown_pct);
const drawdownText = (seg: CareerSegment) =>
  metricText(seg, seg.metrics.max_drawdown_pct);
</script>

<template>
  <ol class="career-tl">
    <li
      v-for="item in items"
      :key="item.key"
      class="career-tl__row"
      :class="rowClass(item)"
    >
      <!-- 左列只在段上写日期：空档的起止就是上下两段的边界，再写一遍是重复 -->
      <div class="career-tl__date" aria-hidden="true">
        <template v-if="item.type !== 'gap'">
          <span class="career-tl__date-start">{{ item.start || "未知" }}</span>
          <span class="career-tl__date-end">→ {{ item.end || "至今" }}</span>
        </template>
      </div>
      <div class="career-tl__axis" aria-hidden="true">
        <span class="career-tl__node" />
      </div>

      <div class="career-tl__body">
        <template v-if="item.type === 'segment'">
          <div class="career-tl__head">
            <span class="career-tl__company">{{
              item.segment.company_name
            }}</span>
            <span v-if="detailed" class="career-tl__pill">
              {{ orgTypeLabel(item.segment.org_type) }}
            </span>
          </div>
          <div class="career-tl__metrics">
            <span>
              年化
              <b :class="returnTone(item.segment)">
                {{ returnText(item.segment) }}
              </b>
            </span>
            <span>
              回撤
              <b :class="drawdownTone(item.segment)">
                {{ drawdownText(item.segment) }}
              </b>
            </span>
            <span v-if="detailed && item.segment.metrics.style_exposure">
              风格 {{ item.segment.metrics.style_exposure }}
            </span>
          </div>
          <p v-if="!item.segment.available" class="career-tl__note">
            {{ segmentNote(item.segment, detailed) }}
          </p>
        </template>

        <template v-else-if="item.type === 'ghost'">
          <div class="career-tl__head">
            <span class="career-tl__company">{{ GHOST_COMPANY_NAME }}</span>
          </div>
          <p class="career-tl__note">{{ item.note }}</p>
        </template>

        <span v-else class="career-tl__remark">{{ item.label }}</span>
      </div>
    </li>

    <!-- 收尾：轴到此为止，跨公司稳定性 + 口径问号 -->
    <li v-if="summary.length" class="career-tl__row is-end">
      <div class="career-tl__date" />
      <div class="career-tl__axis" aria-hidden="true" />
      <div class="career-tl__body">
        <div class="career-tl__summary">
          <span class="career-tl__summary-label">跨公司稳定性</span>
          <span v-for="part in summary" :key="part">{{ part }}</span>
          <BasisTip
            v-if="summaryTip"
            :text="summaryTip"
            aria-label="跨公司稳定性口径说明"
          />
        </div>
      </div>
    </li>
  </ol>
</template>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.career-tl {
  display: flex;
  flex-direction: column;
  padding: 0;
  margin: 0;
  font-size: var(--text-label);
  list-style: none;
}

.career-tl__row {
  display: grid;
  grid-template-columns: 92px 20px minmax(0, 1fr);
  padding: var(--space-2) 0;
}

/* 左列：起点用次级色，终点用三级色——同一格内也有先后 */
.career-tl__date {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  padding-right: var(--space-3);
  font-variant-numeric: tabular-nums;
  line-height: 20px;
}

.career-tl__date-start {
  color: var(--text-secondary);
}

.career-tl__date-end {
  color: var(--text-tertiary-ink);
}

/* 轴贯穿所有行；空档行改虚线，就是「中间没有」本身 */
.career-tl__axis {
  position: relative;
}

.career-tl__axis::before {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 9px;
  content: "";
  border-left: 2px solid var(--border-default);
}

.career-tl__row:first-child .career-tl__axis::before {
  top: 13px;
}

/* 节点：有净值实心（品牌色，唯一一种颜色）；无净值空心；在任加外环 */
.career-tl__node {
  position: absolute;
  top: 8px;
  left: 5px;
  z-index: 1;
  width: 10px;
  height: 10px;
  background: var(--brand-700);
  border-radius: 50%;
}

.is-hollow .career-tl__node {
  background: var(--bg-card);
  border: 2px solid var(--text-tertiary-ink);
}

.is-current .career-tl__node {
  box-shadow:
    0 0 0 2px var(--bg-card),
    0 0 0 4px var(--brand-500);
}

.is-gap .career-tl__node,
.is-end .career-tl__node {
  display: none;
}

/* 空档行压扁：它只是一句备注，不该占一个段的高度 */
.is-gap {
  padding: 0;
}

.is-gap .career-tl__axis::before {
  top: calc(var(--space-1) * -1);
  bottom: calc(var(--space-1) * -1);
  border-left-style: dashed;
}

/* 收尾：轴到第一行文字处停，换一短横表示「到此为止」 */
.is-end {
  padding-bottom: 0;
}

.is-end .career-tl__axis::before {
  top: 0;
  bottom: auto;
  height: 13px;
}

.is-end .career-tl__axis::after {
  position: absolute;
  top: 13px;
  left: 5px;
  width: 10px;
  height: 2px;
  content: "";
  background: var(--border-default);
}

.career-tl__body {
  padding-left: var(--space-3);
  line-height: 20px;
}

.career-tl__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  align-items: center;
}

.career-tl__company {
  font-weight: 600;
  color: var(--text-primary);
}

.is-ghost .career-tl__company {
  font-weight: 400;
  color: var(--text-secondary);
}

/* 机构类型是分类不是状态：中性底，不用品牌色 / 红绿（同 mgr-section__badge--muted） */
.career-tl__pill {
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-tertiary-ink);
  background: var(--bg-muted);
  border-radius: var(--radius-pill);
}

.career-tl__metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 0 var(--space-4);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.career-tl__metrics b {
  font-weight: 500;
  color: var(--text-primary);
}

/* 涨红跌绿只上收益数字（与矩阵表同一组语义变量） */
.career-tl__metrics b.is-up {
  color: var(--color-rise-ink);
}

.career-tl__metrics b.is-down {
  color: var(--color-fall-ink);
}

.career-tl__metrics b.is-na {
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.career-tl__note,
.career-tl__remark,
.career-tl__summary-label {
  margin: 0;
  color: var(--text-tertiary-ink);
}

.career-tl__summary {
  display: flex;
  flex-wrap: wrap;
  gap: 0 var(--space-2);
  align-items: center;
  font-variant-numeric: tabular-nums;
}

@include bp.below("sm") {
  .career-tl__row {
    grid-template-columns: 80px 20px minmax(0, 1fr);
  }
}
</style>
