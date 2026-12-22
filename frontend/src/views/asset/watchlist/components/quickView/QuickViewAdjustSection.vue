<script setup lang="ts">
import { computed } from "vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { AdvisorAdjustGroup, AdvisorHoldingItem } from "@/api/funds";
import { opClassOf, ratioTextOf } from "./quickViewModel";

/**
 * 「成分与调仓」区块（#1468）：抽屉打开时按需拉取，不进列表主请求。
 *
 * `.wqv-row` / `.wqv-adjust` / `.wqv-op*` 是既有 e2e 的定位钩子；样式只保留本区块
 * 独有的调仓明细部分（`.wqv-adjust*` / `.wqv-li*` / `.wqv-op*`），骨架走 `.pd-*`。
 */
const props = defineProps<{
  loading: boolean;
  error: string;
  holdingsCount: number;
  missingCount: number;
  holdings: AdvisorHoldingItem[];
  adjustGroups: AdvisorAdjustGroup[];
  /** 且慢平台：官方接口未覆盖时靠快照推导，空态要额外说明（不是故障） */
  isQieman: boolean;
}>();

/**
 * #1864：调仓只展示最近一组（用户反馈「没必要显示太多」）。
 * 数据源已按日期倒序（getAdvisorAdjusts），取第一组即可；历史调仓在详情页查看。
 * 分组内成分基金超过 5 只折叠，避免抽屉首屏被长列表占满。
 */
const latestAdjust = computed(() => props.adjustGroups[0] ?? null);
const HOLDINGS_PREVIEW = 5;
</script>

<template>
  <DrawerSection title="成分与调仓">
    <p v-if="loading" class="pd-hint">加载中…</p>
    <p v-else-if="error" class="pd-hint">{{ error }}</p>
    <template v-else>
      <dl class="pd-list">
        <div class="pd-row wqv-row">
          <dt class="pd-row__label">成分基金</dt>
          <dd class="pd-row__value">
            <span v-if="holdingsCount">{{ holdingsCount }} 只</span>
            <span v-else>—</span>
            <span v-if="missingCount" class="pd-hint">
              · {{ missingCount }} 只未收录本地
            </span>
          </dd>
        </div>
      </dl>
      <ul v-if="holdings.length" class="wqv-holdings">
        <li
          v-for="h in holdings.slice(0, HOLDINGS_PREVIEW)"
          :key="h.fund_code"
          class="wqv-li"
        >
          <span class="wqv-li__name" :title="h.fund_name || ''">
            {{ h.fund_name || h.fund_code }}
          </span>
          <span v-if="h.after_ratio != null" class="wqv-li__ratio">
            {{ h.after_ratio.toFixed(2) }}%
          </span>
        </li>
        <li v-if="holdings.length > HOLDINGS_PREVIEW" class="wqv-li">
          <span class="pd-hint"
            >另有 {{ holdings.length - HOLDINGS_PREVIEW }} 只，详见详情页</span
          >
        </li>
      </ul>

      <div v-if="latestAdjust" class="wqv-adjusts">
        <div class="wqv-adjust">
          <div class="wqv-adjust__head">
            <span class="wqv-adjust__date"
              >最近调仓 · {{ latestAdjust.adjust_date }}</span
            >
            <span class="pd-hint">{{ latestAdjust.items.length }} 只调整</span>
          </div>
          <ul class="wqv-adjust__list">
            <li
              v-for="it in latestAdjust.items.slice(0, HOLDINGS_PREVIEW)"
              :key="it.fund_code"
              class="wqv-li"
            >
              <span class="wqv-li__name" :title="it.fund_name || ''">
                {{ it.fund_name || it.fund_code }}
              </span>
              <span class="wqv-li__ratio">
                <span :class="opClassOf(it.op_name)">{{ it.op_name }}</span>
                {{ ratioTextOf(it) }}
              </span>
            </li>
            <li
              v-if="latestAdjust.items.length > HOLDINGS_PREVIEW"
              class="wqv-li"
            >
              <span class="pd-hint"
                >另有
                {{ latestAdjust.items.length - HOLDINGS_PREVIEW }}
                只，详见详情页</span
              >
            </li>
          </ul>
        </div>
      </div>
      <p v-else class="pd-hint">
        暂无调仓记录{{ isQieman ? "（官方未收录时需 2 次快照后推导）" : "" }}
      </p>
    </template>
  </DrawerSection>
</template>

<style scoped lang="scss">
/* 成分基金清单：与调仓明细同一紧凑行语言 */
.wqv-holdings {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

/* 调仓明细：按调仓日分组的紧凑列表 */
.wqv-adjusts {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.wqv-adjust__head {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  margin-bottom: var(--space-1);
}

.wqv-adjust__date {
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.wqv-adjust__list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.wqv-li {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
  padding: 2px 0;
  font-size: var(--text-label);
}

.wqv-li__name {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.wqv-li__ratio {
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.wqv-op {
  margin-right: var(--space-1);
  color: var(--text-tertiary-ink);
}

/* 加/减仓用涨跌语义变量（不硬编码色值），其余操作保持中性色 */
.wqv-op--add {
  color: var(--color-rise-ink);
}

.wqv-op--cut {
  color: var(--color-fall-ink);
}
</style>
