<!-- 体检结果表格（2026-12-18）：异常组与其余组共用，行数据由调用方分页后传入。 -->
<script setup lang="ts">
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import type {
  FundCheckupHolding,
  FundCheckupItem
} from "@/api/products/fundCheckup";
import {
  DASH,
  formatPercentile,
  formatRate,
  formatScale,
  formatTenure,
  holdingCaption
} from "../checkupModel";
import CheckupHoldingCell from "./CheckupHoldingCell.vue";

defineOptions({ name: "CheckupTable" });

defineProps<{
  rows: FundCheckupItem[];
  total: number;
  page: number;
  pageSize: number;
}>();

const emit = defineEmits<{
  (e: "page-change", page: number): void;
  (e: "open", code: string): void;
}>();

function dailyTenure(row: FundCheckupItem): string {
  const days = row.managers?.[0]?.days_in_office;
  return formatTenure(days);
}

function peerLabel(row: FundCheckupItem): string {
  // peer_percentiles_for 产出 sharpe/sortino/... 及回撤/波动，不含 annual_return；
  // 用 sharpe 分位代表「同类表现」，缺样本时该键不存在 → DASH。
  return formatPercentile(row.peer_percentile?.sharpe);
}

function rateClass(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value === 0) {
    return "";
  }
  return value > 0 ? "num--rise" : "num--fall";
}

function holdingOf(row: unknown): FundCheckupHolding | null {
  return asRow(row).holding;
}

/** 基金列下辅文案：持有天数 + 账户（资金金额已拆到市值 / 收益两列）。 */
function holdingMeta(row: unknown): string {
  return holdingCaption(holdingOf(row));
}

/** 多账户时把账户名列表放进 title（文案行只写「N 个账户」）。 */
function holdingAccountsTitle(row: unknown): string {
  return holdingOf(row)?.accounts.join("、") ?? "";
}

/** el-table 插槽行类型是 DefaultRow（不含业务字段），渲染前收窄回体检行类型：
 *  收窄只在这一处，模板里不再散落类型断言（对齐 FundRankingTable.asRow）。 */
function asRow(row: unknown): FundCheckupItem {
  return row as FundCheckupItem;
}
</script>

<template>
  <div class="checkup-table">
    <el-table :data="rows" row-key="symbol" class="checkup-table__el">
      <el-table-column label="基金" width="224" fixed="left">
        <template #default="{ row }">
          <div class="checkup-table__fund">
            <el-button
              link
              class="checkup-table__product"
              @click="emit('open', asRow(row).symbol)"
            >
              <ProductDisplay
                compact
                :name="asRow(row).fund_name || asRow(row).symbol"
                :symbol="asRow(row).symbol"
                type-label="基金"
              />
            </el-button>
            <span
              v-if="holdingMeta(row)"
              class="checkup-table__meta"
              :title="holdingAccountsTitle(row)"
            >
              {{ holdingMeta(row) }}
            </span>
          </div>
        </template>
      </el-table-column>

      <el-table-column label="关注标签" min-width="200">
        <template #default="{ row }">
          <span
            v-if="asRow(row).abnormal_labels.length"
            class="checkup-table__labels"
          >
            {{ asRow(row).abnormal_labels.join(" · ") }}
          </span>
          <span
            v-else-if="asRow(row).data_status === 'missing'"
            class="checkup-table__muted"
          >
            风险指标数据不足
          </span>
          <span v-else class="checkup-table__muted">暂无关注项</span>
        </template>
      </el-table-column>

      <el-table-column label="持仓市值" min-width="140" align="right">
        <template #default="{ row }">
          <CheckupHoldingCell :holding="holdingOf(row)" kind="marketValue" />
        </template>
      </el-table-column>

      <el-table-column label="持仓收益" min-width="128" align="right">
        <template #default="{ row }">
          <CheckupHoldingCell :holding="holdingOf(row)" kind="pnl" />
        </template>
      </el-table-column>

      <el-table-column label="年化" min-width="96" align="right">
        <template #default="{ row }">
          <span :class="rateClass(asRow(row).metrics.annual_return)">
            {{ formatRate(asRow(row).metrics.annual_return) }}
          </span>
        </template>
      </el-table-column>

      <el-table-column label="最大回撤" min-width="100" align="right">
        <template #default="{ row }">{{
          formatRate(asRow(row).metrics.max_drawdown)
        }}</template>
      </el-table-column>

      <el-table-column label="同类分位" min-width="96" align="right">
        <template #default="{ row }">{{ peerLabel(asRow(row)) }}</template>
      </el-table-column>

      <el-table-column label="规模" min-width="90" align="right">
        <template #default="{ row }">
          {{
            asRow(row).data_status === "ok"
              ? formatScale(asRow(row).scale)
              : DASH
          }}
        </template>
      </el-table-column>

      <el-table-column label="任期" min-width="80" align="right">
        <template #default="{ row }">{{ dailyTenure(asRow(row)) }}</template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-if="total > pageSize"
      class="checkup-table__pager"
      layout="prev, pager, next"
      :total="total"
      :page-size="pageSize"
      :current-page="page"
      @current-change="emit('page-change', $event)"
    />
  </div>
</template>

<style scoped>
/* 产品单元格：整块（名称 + 代码）可点，把 el-button 重置成撑满列宽的容器；
   下划线只落在名称上（ProductDisplay 内部类走 :deep），作为 hover 反馈。 */
.checkup-table__fund {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.3;
}

.checkup-table__meta {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.checkup-table__product {
  display: flex;
  justify-content: flex-start;
  width: 100%;
  height: auto;
  padding: 0;
  text-align: left;
}

.checkup-table__product :deep(.product-cell) {
  flex: 1;
  min-width: 0;
}

.checkup-table__product:hover :deep(.product-name) {
  text-decoration: underline;
}

.checkup-table__labels {
  color: var(--text-secondary);
}

.checkup-table__muted {
  color: var(--text-tertiary-ink);
}

/* 只给收益列（年化）染色；回撤是风险列，染色会被读成「越低越利好」。
   令牌与同类优选一致（-ink 级，白底 AA 达标）。 */
.num--rise {
  color: var(--color-rise-ink);
}

.num--fall {
  color: var(--color-fall-ink);
}

.checkup-table__pager {
  justify-content: flex-end;
  margin-top: var(--space-3);
}
</style>
