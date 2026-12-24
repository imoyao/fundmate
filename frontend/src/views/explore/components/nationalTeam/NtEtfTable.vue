<!-- frontend/src/views/explore/components/nationalTeam/NtEtfTable.vue -->
<!-- 国家队ETF 明细：今日快照 / 净申赎窗口 / 策略回测 三个视图（SegmentedControl 切换） -->
<script setup lang="ts">
import { computed, ref } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import RiseFallText from "@/components/RiseFallText/index.vue";
import { formatPrice } from "@/utils/pricePrecision";
import type { NtBacktest, NtEtfRow, NtWindows } from "@/types/nationalTeam";
import NtBacktestView from "./NtBacktest.vue";
import { fmtNum } from "./format";

const props = defineProps<{
  rows: NtEtfRow[];
  windows: NtWindows | null;
  backtest: NtBacktest | null;
}>();

type ViewKey = "today" | "flow" | "backtest";
const view = ref<ViewKey>("today");
const VIEW_OPTIONS = [
  { label: "今日快照", value: "today" },
  { label: "净申赎", value: "flow" },
  { label: "回测", value: "backtest" }
] as const;

type SortKey =
  | "name"
  | "price"
  | "pct"
  | "amountYi"
  | "sharesYi"
  | "netBuyYi"
  | "huijinYi"
  | "mktcapYi";
const sortKey = ref<SortKey>("netBuyYi");
const sortDir = ref<"asc" | "desc">("desc");

function toggleSort(k: SortKey) {
  if (sortKey.value === k) {
    sortDir.value = sortDir.value === "asc" ? "desc" : "asc";
  } else {
    sortKey.value = k;
    sortDir.value = "desc";
  }
}

const sortedRows = computed<NtEtfRow[]>(() => {
  const k = sortKey.value;
  const dir = sortDir.value === "asc" ? 1 : -1;
  return [...props.rows].sort((a, b) => {
    const av = a[k];
    const bv = b[k];
    if (typeof av === "number" && typeof bv === "number")
      return (av - bv) * dir;
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    return String(av).localeCompare(String(bv)) * dir;
  });
});

function arrow(k: SortKey): string {
  if (sortKey.value !== k) return "";
  return sortDir.value === "asc" ? "↑" : "↓";
}
</script>

<template>
  <div class="nt-table-wrap">
    <div class="nt-table-head">
      <SegmentedControl
        v-model="view"
        :options="VIEW_OPTIONS"
        size="small"
        aria-label="国家队ETF视图"
      />
      <span class="nt-table-hint">
        点击表头可排序 · 份额单位为亿份（全市场口径，非国家队实际持仓）
      </span>
    </div>

    <!-- ===== 今日快照 ===== -->
    <div v-if="view === 'today'" class="nt-scroll">
      <table class="nt-table">
        <thead>
          <tr>
            <th class="c-name" @click="toggleSort('name')">
              标的{{ arrow("name") }}
            </th>
            <th>跟踪指数</th>
            <th class="num" @click="toggleSort('price')">
              价格{{ arrow("price") }}
            </th>
            <th class="num" @click="toggleSort('pct')">
              涨跌{{ arrow("pct") }}
            </th>
            <th class="num" @click="toggleSort('amountYi')">
              成交额{{ arrow("amountYi") }}
            </th>
            <th class="num" @click="toggleSort('sharesYi')">
              份额{{ arrow("sharesYi") }}
            </th>
            <th class="num" @click="toggleSort('netBuyYi')">
              日净申赎{{ arrow("netBuyYi") }}
            </th>
            <th class="num" @click="toggleSort('huijinYi')">
              汇金持仓{{ arrow("huijinYi") }}
            </th>
            <th class="num" @click="toggleSort('mktcapYi')">
              规模{{ arrow("mktcapYi") }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in sortedRows" :key="r.code">
            <td class="c-name">
              <span class="nt-name">{{ r.name }}</span>
              <span class="nt-code">{{ r.code }}</span>
            </td>
            <td class="nt-index">{{ r.indexName }}</td>
            <td class="num">{{ formatPrice(r.price, "etf") }}</td>
            <td class="num">
              <RiseFallText
                v-if="r.pct !== null"
                :value="r.pct"
                suffix="%"
                :precision="2"
                size="sm"
              />
              <span v-else>—</span>
            </td>
            <td class="num">{{ fmtNum(r.amountYi) }}</td>
            <td class="num">
              {{ fmtNum(r.sharesYi) }}
              <span
                v-if="!r.shareFresh"
                class="nt-stale"
                title="深市份额可能滞后一天（主源口径）"
                >*</span
              >
            </td>
            <td class="num">
              <RiseFallText
                v-if="r.netBuyYi !== null"
                :value="r.netBuyYi"
                suffix="亿"
                :precision="2"
                size="sm"
              />
              <span v-else>—</span>
            </td>
            <td class="num">{{ r.huijinYi ? fmtNum(r.huijinYi) : "—" }}</td>
            <td class="num">{{ r.mktcapYi ? fmtNum(r.mktcapYi) : "—" }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- ===== 净申赎窗口 ===== -->
    <div v-else-if="view === 'flow'" class="nt-flow">
      <div v-if="windows" class="nt-flow-total">
        <span class="nt-flow-total__label">合计净申赎</span>
        <span class="nt-flow-total__item">
          近1日
          <RiseFallText
            :value="windows.d1 ?? 0"
            suffix="亿"
            :precision="2"
            size="sm"
          />
        </span>
        <span class="nt-flow-total__item">
          近5日
          <RiseFallText
            :value="windows.d5 ?? 0"
            suffix="亿"
            :precision="2"
            size="sm"
          />
        </span>
        <span class="nt-flow-total__item">
          近20日
          <RiseFallText
            :value="windows.d20 ?? 0"
            suffix="亿"
            :precision="2"
            size="sm"
          />
        </span>
      </div>
      <div class="nt-scroll">
        <table class="nt-table">
          <thead>
            <tr>
              <th class="c-name">标的</th>
              <th>跟踪指数</th>
              <th class="num">近1日(亿)</th>
              <th class="num">近5日(亿)</th>
              <th class="num">近20日(亿)</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in rows" :key="r.code">
              <td class="c-name">
                <span class="nt-name">{{ r.name }}</span>
                <span class="nt-code">{{ r.code }}</span>
              </td>
              <td class="nt-index">{{ r.indexName }}</td>
              <td class="num">
                <RiseFallText
                  v-if="r.d1Yi !== null"
                  :value="r.d1Yi"
                  suffix="亿"
                  :precision="2"
                  size="sm"
                />
                <span v-else>—</span>
              </td>
              <td class="num">
                <RiseFallText
                  v-if="r.d5Yi !== null"
                  :value="r.d5Yi"
                  suffix="亿"
                  :precision="2"
                  size="sm"
                />
                <span v-else>—</span>
              </td>
              <td class="num">
                <RiseFallText
                  v-if="r.d20Yi !== null"
                  :value="r.d20Yi"
                  suffix="亿"
                  :precision="2"
                  size="sm"
                />
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== 策略回测 ===== -->
    <NtBacktestView v-else :backtest="backtest" />
  </div>
</template>

<style lang="scss" scoped>
.nt-table-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.nt-table-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
}

.nt-table-hint {
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-scroll {
  overflow-x: auto;
}

.nt-table {
  min-width: 100%;
  font-size: var(--text-small);
  border-collapse: collapse;

  th,
  td {
    padding: 9px 10px;
    white-space: nowrap;
    border-bottom: 1px solid var(--border-light);
  }

  th {
    font-size: var(--text-label);
    font-weight: 500;
    color: var(--text-tertiary);
    text-align: left;
    cursor: default;
    user-select: none;
  }

  th.num {
    text-align: right;
    cursor: pointer;
  }

  td.num {
    font-variant-numeric: tabular-nums;
    text-align: right;
  }

  tbody tr:hover {
    background: var(--bg-hover);
  }
}

.c-name {
  position: sticky;
  left: 0;
  z-index: 1;
  min-width: 150px;
  background: var(--bg-card);
}

.nt-name {
  color: var(--text-primary);
}

.nt-code {
  margin-left: 6px;
  font-family: var(--font-mono);
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-index {
  color: var(--text-secondary);
}

.nt-stale {
  color: var(--color-warning);
  cursor: help;
}

.nt-flow-total {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: baseline;
  padding: 8px 10px;
  background: var(--bg-soft);
  border-radius: var(--radius-md);
}

.nt-flow-total__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.nt-flow-total__item {
  font-size: var(--text-small);
  color: var(--text-secondary);
}
</style>
