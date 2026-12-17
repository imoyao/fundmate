<script setup lang="ts">
import type { ManagerHoldingsResult } from "@/api/products";

/**
 * 代表作前十大重仓（#980 拆分，#1970 扩展；2026-12-17 重设计）。
 *
 * 口径标签必须展示：否则「只披露 10 只」会被误读成「只买了 10 只」。
 *
 * 重设计：风格标签已上移到画像头部（ManagerIdentity），本区不再重复渲染；
 * 标题也不再写基金名（「任职基金」列表里已展示一次，避免同一字段一页多处）。
 */
const props = defineProps<{
  holdings: ManagerHoldingsResult | null;
  failed: boolean;
}>();

const DASH = "—";
</script>

<template>
  <div v-if="holdings && holdings.rows.length" class="mgr-section__holdings">
    <h4 class="mgr-section__subtitle">前十大重仓</h4>
    <!-- table-col-allow: 3 列表，#/占净值比是窄数字列，余量给唯一文本列（#3210） -->
    <el-table :data="holdings.rows" size="small" class="mgr-section__table">
      <el-table-column label="#" width="48">
        <template #default="{ row }">{{ row.rank }}</template>
      </el-table-column>
      <el-table-column label="股票" min-width="140">
        <template #default="{ row }">
          <span class="mgr-section__stock">{{
            row.stock_name || row.stock_code
          }}</span>
        </template>
      </el-table-column>
      <el-table-column label="占净值比" align="right" width="110">
        <template #default="{ row }">
          <span class="mgr-section__ratio">
            {{ row.ratio == null ? DASH : row.ratio.toFixed(2) + "%" }}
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
    </p>
  </div>
  <p v-else-if="failed" class="mgr-section__hint">重仓明细读取失败</p>
  <p v-else-if="holdings?.empty_reason" class="mgr-section__hint">
    {{ holdings.empty_reason }}
  </p>
</template>

<style lang="scss" scoped>
@use "./mgr-base";
</style>
