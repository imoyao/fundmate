<!-- frontend/src/views/explore/components/nationalTeam/NtBacktest.vue -->
<!-- 策略回测视图（来自兜底源 da.cony.fun）：信号日次日买入、持有 N 日收盘卖出。 -->
<script setup lang="ts">
import { computed } from "vue";
import type {
  ConyNStat,
  NtBacktest as NtBacktestModel
} from "@/types/nationalTeam";

const props = defineProps<{ backtest: NtBacktestModel | null }>();

const rows = computed(() => props.backtest?.results ?? []);

function winPct(s: ConyNStat): string {
  return typeof s?.sig_win === "number" ? `${s.sig_win}%` : "—";
}
function avgPct(s: ConyNStat): string {
  if (typeof s?.sig_avg !== "number") return "—";
  return `${s.sig_avg >= 0 ? "+" : ""}${s.sig_avg}%`;
}
</script>

<template>
  <div class="nt-backtest">
    <template v-if="backtest && rows.length">
      <p class="nt-backtest__method">{{ backtest.method }}</p>
      <div class="nt-bt-scroll">
        <table class="nt-bt-table">
          <thead>
            <tr>
              <th class="c-name">标的</th>
              <th class="num">N1胜率</th>
              <th class="num">N1均值</th>
              <th class="num">N2胜率</th>
              <th class="num">N2均值</th>
              <th class="num">N5胜率</th>
              <th class="num">N5均值</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="b in rows" :key="b.code">
              <td class="c-name">
                <span class="nt-bt-name">{{ b.name }}</span>
                <span class="nt-bt-code">{{ b.code }}</span>
              </td>
              <td class="num">{{ winPct(b.N1) }}</td>
              <td class="num">{{ avgPct(b.N1) }}</td>
              <td class="num">{{ winPct(b.N2) }}</td>
              <td class="num">{{ avgPct(b.N2) }}</td>
              <td class="num">{{ winPct(b.N5) }}</td>
              <td class="num">{{ avgPct(b.N5) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="nt-backtest__note">
        回测区间 {{ backtest.period }}：信号日次日买入、持有 N
        日收盘卖出，与全部交易日同法对比。历史统计不代表未来。
      </p>
    </template>
    <div v-else class="nt-backtest__empty">
      兜底源暂不可用，暂无策略回测数据
    </div>
  </div>
</template>

<style lang="scss" scoped>
.nt-backtest__method,
.nt-backtest__note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-tertiary);
}

.nt-bt-scroll {
  margin: 8px 0;
  overflow-x: auto;
}

.nt-bt-table {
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
  }

  th.num,
  td.num {
    font-variant-numeric: tabular-nums;
    text-align: right;
  }

  tbody tr:hover {
    background: var(--bg-hover);
  }
}

.nt-bt-name {
  color: var(--text-primary);
}

.nt-bt-code {
  margin-left: 6px;
  font-family: var(--font-mono);
  font-size: var(--text-label);
  color: var(--text-tertiary);
}

.nt-backtest__empty {
  padding: 24px;
  font-size: var(--text-small);
  color: var(--text-tertiary);
  text-align: center;
}
</style>
