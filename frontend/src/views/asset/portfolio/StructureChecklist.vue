<!--
  组合结构清单（#1943 P1）：把同源集中 / 权重集中 / 穿透股仓三块事实汇总成一张
  红黄绿阈值诊断表。

  口径纪律（与后端 `portfolio_structure_checklist.py` 同源）：
  - 阈值不是这里定的：每行的阈值文案由后端 `threshold_text` 原样带出；
  - **只做汇总，不出总分**——四项不加总、不评级（阈值诊断 ≠ 评级，更不是买卖建议）；
  - 档位同时给**文字标签**（需核查 / 留意 / 未超阈值 / 数据不足），不靠颜色单独编码；
  - 缺数一律「—」并显示后端给的 `note`，**不补 0、不当成合格**。
-->
<template>
  <section class="checklist">
    <div class="checklist__head">
      <h3 class="checklist__title">结构清单</h3>
      <BasisTip
        v-if="headerInfo"
        :text="headerInfo"
        aria-label="结构清单口径说明"
      />
    </div>

    <p v-if="!checklist" class="checklist__hint">结构清单暂不可用</p>

    <template v-else>
      <p v-if="!usable" class="checklist__hint">
        {{ checklist.reason ?? "结构清单暂时算不出来" }}
      </p>
      <template v-else>
        <dl class="checklist__summary">
          <div
            v-for="seg in segments"
            :key="seg.level"
            class="checklist__summary-item"
          >
            <dt class="checklist__summary-label">{{ seg.label }}</dt>
            <dd class="checklist__summary-count" :class="levelClass(seg.level)">
              {{ seg.count }}
            </dd>
          </div>
        </dl>

        <ul class="checklist__list">
          <li
            v-for="item in checklist.items"
            :key="item.key"
            class="checklist__row"
          >
            <span class="checklist__level" :class="levelClass(item.level)">
              {{ item.level_label }}
            </span>
            <span class="checklist__body">
              <span class="checklist__row-head">
                <span class="checklist__name">{{ item.title }}</span>
                <span class="checklist__value" :class="levelClass(item.level)">
                  {{ formatValuePct(item.value_pct) }}
                </span>
              </span>
              <span v-if="item.threshold_text" class="checklist__meta">
                阈值 {{ item.threshold_text }}
                <template v-if="item.detail"> · {{ item.detail }}</template>
              </span>
              <span v-if="item.note" class="checklist__meta">
                {{ item.note }}
              </span>
            </span>
          </li>
        </ul>
      </template>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { PortfolioStructureChecklist } from "@/api/holdingOverlap";
import {
  checklistUsable,
  formatValuePct,
  levelClass,
  summarySegments
} from "./structureChecklistModel";

defineOptions({ name: "StructureChecklist" });

const props = defineProps<{
  checklist: PortfolioStructureChecklist | null;
}>();

const usable = computed(() => checklistUsable(props.checklist));
const segments = computed(() => summarySegments(props.checklist));

/** 口径与 caveats 一律进问号（不上页面正文） */
const headerInfo = computed(() => {
  const c = props.checklist;
  if (!c) return "";
  return [c.age_note ?? "", ...(c.caveats ?? [])].filter(Boolean).join(" ");
});
</script>

<style scoped>
.checklist {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-default);
}

.checklist__head {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.checklist__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-secondary);
}

.checklist__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.checklist__summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
  margin: 0;
}

.checklist__summary-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.checklist__summary-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.checklist__summary-count {
  margin: 0;
  font-size: var(--text-num-strong);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.checklist__list {
  display: flex;
  flex-direction: column;
  padding: 0;
  margin: 0;
  list-style: none;
}

.checklist__row {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  padding: var(--space-2) 0;
  border-top: 1px solid var(--border-subtle);
}

.checklist__row:first-child {
  border-top: none;
}

/* 档位徽章：文字级色 + 中文标签同时出现（不靠颜色单独编码，色盲可读） */
.checklist__level {
  flex-shrink: 0;
  min-width: 52px;
  padding: 1px var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 18px;
  color: var(--text-secondary);
  text-align: center;
  background: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.checklist__level.is-alert,
.checklist__value.is-alert,
.checklist__summary-count.is-alert {
  color: var(--color-danger-ink);
}

.checklist__level.is-watch,
.checklist__value.is-watch,
.checklist__summary-count.is-watch {
  color: var(--color-warning-ink);
}

.checklist__level.is-unknown,
.checklist__value.is-unknown,
.checklist__summary-count.is-unknown {
  color: var(--text-tertiary-ink);
}

.checklist__body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.checklist__row-head {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.checklist__name {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.checklist__value {
  font-size: var(--text-body);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.checklist__meta {
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
  overflow-wrap: anywhere;
}
</style>
