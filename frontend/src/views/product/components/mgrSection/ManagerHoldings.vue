<script setup lang="ts">
import type { ManagerHoldingsResult } from "@/api/products";
import { stockDetailRoute } from "@/utils/stockRoute";
import { IconifyIconOffline } from "@/components/ReIcon";
import { useIndustryCrowding } from "@/composables/useIndustryCrowding";
import IndustryCrowdingTag from "../IndustryCrowdingTag.vue";
import type { CrowdingCell } from "../marketContextModel";

/**
 * 代表作前十大重仓（#980 拆分，#1970 扩展；2026-12-17 重设计；2026-12-23 补跳转）。
 *
 * 口径标签必须展示：否则「只披露 10 只」会被误读成「只买了 10 只」。
 *
 * 重设计：风格标签已上移到画像头部（ManagerIdentity），本区不再重复渲染；
 * 标题也不再写基金名（「任职基金」列表里已展示一次，避免同一字段一页多处）。
 *
 * 跳转：股票名 → 站内个股详情（前缀规则收口在 `@/utils/stockRoute`，
 * 与基金「持仓明细」同一份实现）。北交所/港股站内未收录 ⇒ 不建链、不显 hover，
 * 比「点了跳 404」诚实。
 */
const props = defineProps<{
  holdings: ManagerHoldingsResult | null;
  failed: boolean;
}>();

const DASH = "—";

const { index: crowdingIndex, date: crowdingDate } = useIndustryCrowding();

function crowdingOf(code: string | null): CrowdingCell | undefined {
  return code ? crowdingIndex.value.get(code) : undefined;
}

/** 环比文字：增持/减持带符号百分点，新进给「新进」，不可判给「—」 */
function deltaText(v: number | null | undefined): string {
  if (v == null) return DASH;
  const sign = v > 0 ? "+" : v < 0 ? "-" : "";
  return `${sign}${Math.abs(v).toFixed(2)}`;
}

const DELTA_KEYS: Record<string, string> = {
  new: "新进",
  hold: "持平",
  add: "增持",
  reduce: "减持"
};
</script>

<template>
  <div v-if="holdings && holdings.rows.length" class="mgr-section__holdings">
    <h4 class="mgr-section__subtitle">前十大重仓</h4>
    <!-- table-col-allow: 股票名是唯一弹性列（名称长度不可预估），其余四列为定宽数字列，已由 el-table 横滚兜底 -->
    <el-table :data="holdings.rows" size="small" class="mgr-section__table">
      <el-table-column label="#" width="48">
        <template #default="{ row }">{{ row.rank }}</template>
      </el-table-column>
      <el-table-column label="股票" min-width="140">
        <template #default="{ row }">
          <RouterLink
            v-if="stockDetailRoute(row.stock_code)"
            class="mgr-section__stock mgr-section__fund-link mgr-section__stock-link"
            :to="stockDetailRoute(row.stock_code)"
          >
            {{ row.stock_name || row.stock_code }}
            <IconifyIconOffline
              icon="ep:arrow-right"
              class="mgr-section__stock-arrow"
              aria-hidden="true"
            />
          </RouterLink>
          <span v-else class="mgr-section__stock">{{
            row.stock_name || row.stock_code
          }}</span>
        </template>
      </el-table-column>
      <el-table-column label="行业" width="88">
        <template #default="{ row }">
          <span class="mgr-section__industry">{{
            row.industry_name || DASH
          }}</span>
        </template>
      </el-table-column>
      <el-table-column label="拥挤度" align="right" width="92">
        <template #default="{ row }">
          <IndustryCrowdingTag :cell="crowdingOf(row.industry_code)" />
        </template>
      </el-table-column>
      <el-table-column label="占净值比" align="right" width="110">
        <template #default="{ row }">
          <span class="mgr-section__ratio">
            {{ row.ratio == null ? DASH : row.ratio.toFixed(2) + "%" }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="环比" align="right" width="110">
        <template #default="{ row }">
          <!-- 环比用**中性墨色**，不用涨跌色：加仓/减仓是仓位意图，不是盈亏 -->
          <span class="mgr-section__delta">
            <span class="mgr-section__delta-value">{{
              row.delta_key === "new" ? "" : deltaText(row.ratio_delta)
            }}</span>
            <span v-if="row.delta_key" class="mgr-section__delta-key">{{
              DELTA_KEYS[row.delta_key]
            }}</span>
          </span>
        </template>
      </el-table-column>
      <el-table-column label="持仓市值" align="right" width="120">
        <template #default="{ row }">
          <span class="mgr-section__ratio">
            {{ row.market_value == null ? DASH : row.market_value.toFixed(0) }}
            <span class="mgr-section__unit">万元</span>
          </span>
        </template>
      </el-table-column>
    </el-table>
    <p class="mgr-section__note">
      报告期 {{ holdings.report_period }}（{{ holdings.basis_label }}）
      <template v-if="holdings.total_ratio != null">
        ，前 {{ holdings.rows.length }} 大合计占净值
        {{ holdings.total_ratio.toFixed(2) }}%
      </template>
      · 行业拥挤度更新：{{ crowdingDate || "暂无" }}
    </p>
  </div>
  <p v-else-if="failed" class="mgr-section__hint">重仓明细读取失败</p>
  <!-- 后端给的定调说明（如「无在任满一年的基金」）：是整张档案的脚注，
       与上方区块同用大块节距（--space-loose），不再零间距贴着 -->
  <p
    v-else-if="holdings?.empty_reason"
    class="mgr-section__hint mgr-section__holdings-empty"
  >
    {{ holdings.empty_reason }}
  </p>
</template>

<style lang="scss" scoped>
@use "./mgr-base";

.mgr-section__holdings-empty {
  margin-top: var(--space-loose);
}

.mgr-section__delta {
  display: inline-flex;
  gap: var(--space-1);
  align-items: baseline;
  justify-content: flex-end;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.mgr-section__delta-key {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mgr-section__unit {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mgr-section__industry {
  color: var(--text-secondary);
}

.mgr-section__stock-link {
  display: inline-flex;
  gap: 2px;
  align-items: center;
  cursor: pointer;
}

.mgr-section__stock-arrow {
  flex: none;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  transition:
    color 150ms ease,
    transform 150ms ease;
}

.mgr-section__stock-link:hover .mgr-section__stock-arrow {
  color: var(--brand-ink);
  transform: translateX(1px);
}
</style>
