<template>
  <!-- 分红记账证据缺口（2026-12-18）：有分红流水却缺带份额买入流水，或分红早于建仓。
       021180 实测三笔分红记在唯一买入之前、金额还按当前份额算——两头都错。
       闸门已堵住新增错误分红；这里把存量错账与「只记了持仓」的标的摆出来，
       引导用户先补流水，再按真实持有重算。品种无关（基金 / 股票 / ETF 同判据）。 -->
  <section class="dividend-evidence" aria-label="分红记账证据缺口">
    <button
      type="button"
      class="dividend-evidence__toggle"
      :aria-expanded="open"
      @click="open = !open"
    >
      <span class="dividend-evidence__toggle-title">
        {{ missingCount }} 只持仓的分红缺买入证据 / 记在买入之前
      </span>
      <span class="dividend-evidence__toggle-action">
        {{ open ? "收起" : "去处理" }}
      </span>
    </button>

    <template v-if="open">
      <!-- 标题只在折叠按钮那行出现一次（2026-12-21 评审稿 §3.1） -->
      <header class="dividend-evidence__head">
        <p class="dividend-evidence__desc">
          分红只在能确认「什么时候买入」时才记：没有买入流水（只有卖出不算）、
          历史买入没记数量/份额，或分红日期早于第一笔买入，就没法判断该不该记、
          该按多少份额算。请先把买入流水（含数量/份额）补进「交易记录」，
          再对已有错账点「重算」按真实持有重记。
        </p>
      </header>

      <ul class="dividend-evidence__list">
        <li
          v-for="item in items"
          :key="item.position_id"
          class="dividend-evidence__row"
        >
          <div class="dividend-evidence__row-title">
            <span class="dividend-evidence__name">
              {{ reconGroupTitle(item.symbol, item.name) }}
              <span class="dividend-evidence__symbol">
                {{ reconSymbolCode(item.symbol) }}
              </span>
            </span>
            <el-tag
              v-if="item.reason === 'no_buy_flow'"
              type="warning"
              size="small"
            >
              缺买入流水
            </el-tag>
            <el-tag
              v-else-if="item.reason === 'buy_flow_missing_shares'"
              type="warning"
              size="small"
            >
              缺买入数量
            </el-tag>
            <el-tag
              v-else-if="item.reason === 'dividend_before_buy_manual'"
              type="warning"
              size="small"
            >
              需人工核对
            </el-tag>
            <el-tag v-else type="danger" size="small">
              分红记在买入之前
            </el-tag>
          </div>

          <p class="dividend-evidence__nums">
            <span>{{ reconCount(item.dividend_count, "笔分红") }}</span>
            <span>首笔分红 {{ reconTradeDate(item.first_dividend_date) }}</span>
            <span v-if="item.first_buy_date">
              首笔买入 {{ reconTradeDate(item.first_buy_date) }}
            </span>
            <span v-else>没有买入流水</span>
          </p>

          <p class="dividend-evidence__hint">{{ item.remedy.hint }}</p>

          <div class="dividend-evidence__actions">
            <el-button
              size="small"
              type="primary"
              plain
              :loading="busyIds.includes(item.position_id)"
              @click="emit('go-transactions', item)"
            >
              {{
                item.remedy.action === "fill_buy_shares"
                  ? "去补买入数量"
                  : item.remedy.action === "manual_review"
                    ? "查看分红流水"
                    : "去补买入流水"
              }}
            </el-button>
            <el-button
              v-if="item.recomputable"
              size="small"
              type="danger"
              plain
              :disabled="busyIds.includes(item.position_id)"
              @click="emit('recompute', item)"
            >
              重算分红
            </el-button>
            <el-button
              v-if="recomputeLogs[item.position_id]"
              size="small"
              plain
              :disabled="busyIds.includes(item.position_id)"
              @click="emit('undo', item)"
            >
              撤销上次重算
            </el-button>
          </div>
        </li>
      </ul>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { DividendEvidenceItem } from "@/api/reconciliation";
import {
  reconCount,
  reconGroupTitle,
  reconSymbolCode,
  reconTradeDate
} from "../utils/reconDisplay";

defineOptions({ name: "DividendBuyEvidencePanel" });

const props = defineProps<{
  items: DividendEvidenceItem[];
  /** 已重算过的持仓 → log_id，用于展示「撤销」入口 */
  recomputeLogs: Record<number, number>;
  /** 正在处理（重算 / 撤销）的持仓 id */
  busyIds: number[];
}>();

const emit = defineEmits<{
  (e: "go-transactions", item: DividendEvidenceItem): void;
  (e: "recompute", item: DividendEvidenceItem): void;
  (e: "undo", item: DividendEvidenceItem): void;
}>();

const open = ref(false);

/** 必须补买流/补数量的条数（recomputable 的可以先重算，但补流水仍是根因解法） */
const missingCount = computed(
  () =>
    props.items.filter(
      i =>
        i.remedy.action === "add_buy_flow" ||
        i.remedy.action === "fill_buy_shares"
    ).length
);
</script>

<style scoped>
.dividend-evidence {
  padding: var(--space-3) var(--space-standard);
  margin-bottom: var(--space-standard);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-left: 3px solid var(--color-warning);
  border-radius: var(--radius-card);
}

.dividend-evidence__toggle {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 0;
  font-family: var(--font-ui);
  cursor: pointer;
  background: transparent;
  border: none;
}

.dividend-evidence__toggle-title {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.dividend-evidence__toggle-action {
  flex: none;
  font-size: var(--text-label);
  color: var(--brand-ink);
}

.dividend-evidence__head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.dividend-evidence__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.dividend-evidence__desc,
.dividend-evidence__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.dividend-evidence__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: 0;
  margin: var(--space-3) 0 0;
  list-style: none;
}

.dividend-evidence__row {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}

.dividend-evidence__row:first-child {
  padding-top: 0;
  border-top: none;
}

.dividend-evidence__row-title {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.dividend-evidence__name {
  font-weight: 600;
  color: var(--text-primary);
}

.dividend-evidence__symbol {
  margin-left: var(--space-1);
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-secondary);
}

.dividend-evidence__nums {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.dividend-evidence__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-1);
}
</style>
