<script setup lang="ts">
import { computed } from "vue";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { AdvisorAdjustGroup, AdvisorHoldingItem } from "@/api/funds";
import { opClassOf, ratioTextOf } from "./quickViewModel";

/**
 * 「成分与调仓」区块（#1468）：抽屉打开时按需拉取，不进列表主请求。
 *
 * 2026-12-21 用户反馈后调整：「成分股显示出来、调仓做一个最近的就可以了」——
 * 成分基金不再是「N 只」一个计数，而是列出明细（名称 + 当前占比）；
 * 调仓只展示**最近一次**（`latestAdjust`），历史留在详情页。
 *
 * `.wqv-row` / `.wqv-adjust` / `.wqv-op*` 是既有 e2e 的定位钩子；样式只保留本区块
 * 独有的调仓明细部分（`.wqv-adjust*` / `.wqv-li*` / `.wqv-op*`），骨架走 `.pd-*`。
 */
const props = defineProps<{
  loading: boolean;
  error: string;
  holdingsCount: number;
  missingCount: number;
  /** 成分基金（按占比降序） */
  holdingsList: AdvisorHoldingItem[];
  /** 最近一次调仓；无调仓记录时为 null */
  latestAdjust: AdvisorAdjustGroup | null;
  /** 且慢平台：官方接口未覆盖时靠快照推导，空态要额外说明（不是故障） */
  isQieman: boolean;
}>();

/** 成分条数多的（如 20+）先折叠，避免把抽屉拉长；「展开全部」由用户点开 */
const SHOW_LIMIT = 8;
const visibleHoldings = computed(() => props.holdingsList.slice(0, SHOW_LIMIT));
const hasMore = computed(() => props.holdingsList.length > SHOW_LIMIT);

function pctOf(v: number | null | undefined): string {
  return v == null ? "—" : `${Number(v).toFixed(2)}%`;
}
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

      <!-- 成分基金明细：名称 + 当前占比（用户 2026-12-21：成分股要显示出来，不要只给一个数） -->
      <ul v-if="visibleHoldings.length" class="wqv-holdings">
        <li
          v-for="h in visibleHoldings"
          :key="h.fund_code"
          class="wqv-li"
          :title="h.fund_name || h.fund_code"
        >
          <span class="wqv-li__name">{{ h.fund_name || h.fund_code }}</span>
          <span class="wqv-li__ratio">{{ pctOf(h.after_ratio) }}</span>
        </li>
      </ul>
      <p v-if="hasMore" class="pd-hint">
        仅列前 {{ SHOW_LIMIT }} 只（按占比降序），完整清单见详情页
      </p>

      <!-- 调仓：只给最近一次（用户反馈「没有必要显示太多」） -->
      <div v-if="latestAdjust" class="wqv-adjusts">
        <div class="wqv-adjust">
          <div class="wqv-adjust__head">
            <span class="wqv-adjust__date">{{ latestAdjust.adjust_date }}</span>
            <span class="pd-hint">{{ latestAdjust.items.length }} 只调整</span>
          </div>
          <ul class="wqv-adjust__list">
            <li
              v-for="it in latestAdjust.items"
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
/* 成分基金明细：与调仓明细同一行语言（名称省略 + 右侧占比） */
.wqv-holdings {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

/* 调仓明细：紧凑列表（不再按调仓日分组——只展示最近一次） */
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
