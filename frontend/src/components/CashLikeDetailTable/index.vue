<!--
  CashLikeDetailTable · 账外类现金逐产品明细表（全面盘点 / 账户详情共用）

  背景：同一份数据此前有两张表——全面盘点页是 el-table（产品信息 + 归属账户 +
  本金 + 累计收益 + 合计 + 操作），账户详情页是手写 <table>（产品 + 类型 +
  本金净额 + 其中收益 + 笔数）。列名、字号、行高、类型徽标位置全不一致，
  同一个「类现金」在两页看起来像两套东西。

  收口成唯一实现：视觉基线走全站 `el-table`（`src/style/el-table.css`）+
  `@/constants/tableStyles` 的字号字重，列语义固定为
  产品信息 / [归属账户] / 在途本金 / 累计收益 / 合计 / 笔数 / [操作]。
  方括号列按宿主开关：全面盘点跨账户、且每行可发起「到期回款」；账户详情页
  只在一个账户内展示，回款入口在区块标题行右侧（一个动作只有一个入口）。

  「在途本金」这个列名是刻意的（用户问过「是指持有的本金还是投入的本金」）：
  它绑定 `net_amount = 买入 − 已回款`，是**还没回到现金账户的钱**，不是投入成本；
  表头带说明，页脚再给一次口径，避免被读成「我投了多少」。
-->
<template>
  <el-table
    v-loading="loading"
    :data="items"
    style="width: 100%"
    :header-cell-style="TABLE_HEADER_STYLE"
    :cell-style="TABLE_CELL_STYLE"
    :empty-text="emptyText"
  >
    <el-table-column label="产品信息" min-width="180" show-overflow-tooltip>
      <template #default="{ row }">
        <ProductDisplay
          :name="row.name"
          :symbol="row.symbol || ''"
          :type-label="row.asset_type_label"
        />
      </template>
    </el-table-column>
    <el-table-column
      v-if="showLedger"
      prop="ledger_name"
      label="归属账户"
      min-width="130"
      show-overflow-tooltip
    />
    <el-table-column min-width="120" align="right">
      <template #header>
        <el-tooltip
          content="尚未回款的在途本金 = 买入 − 已回款，不含收益；不是投入成本"
          placement="top"
        >
          <span class="cash-like-th">在途本金</span>
        </el-tooltip>
      </template>
      <template #default="{ row }">
        <MoneyDisplay
          :value="row.net_amount"
          :show-sign="false"
          :auto-color="false"
          size="sm"
        />
      </template>
    </el-table-column>
    <el-table-column label="累计收益" min-width="110" align="right">
      <template #default="{ row }">
        <MoneyDisplay
          :value="row.income_amount"
          :show-sign="false"
          :auto-color="false"
          size="sm"
        />
      </template>
    </el-table-column>
    <el-table-column label="合计" min-width="120" align="right">
      <template #default="{ row }">
        <MoneyDisplay
          :value="row.total_amount"
          :show-sign="false"
          :auto-color="false"
          size="sm"
        />
      </template>
    </el-table-column>
    <el-table-column label="笔数" width="70" align="right">
      <template #default="{ row }">{{ row.txn_count }}</template>
    </el-table-column>
    <!-- 逆回购只有「买入」被导入时在途本金只增不减（#3087）：到期回款是它唯一的出口 -->
    <el-table-column v-if="showAction" label="操作" width="110" align="center">
      <template #default="{ row }">
        <el-button
          v-if="canSettle(row as CashLikeDetailRow)"
          link
          type="primary"
          @click="emit('settle', row as CashLikeDetailRow)"
        >
          到期回款
        </el-button>
        <span v-else class="cash-like-noop">--</span>
      </template>
    </el-table-column>

    <template v-if="total != null" #append>
      <div class="cash-like-footer">
        <span class="cash-like-footer__label">类现金合计</span>
        <span class="cash-like-footer__value">
          <MoneyDisplay :value="total" :show-sign="false" />
        </span>
        <BasisTip
          class="cash-like-footer__hint"
          text="在途本金尚未回款部分（买入 − 已回款，不含收益）；已计入总资产，此处不重复加总。"
          aria-label="在途本金口径说明"
        />
      </div>
    </template>
  </el-table>
</template>

<script setup lang="ts">
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import BasisTip from "@/components/BasisTip/index.vue";
import { TABLE_CELL_STYLE, TABLE_HEADER_STYLE } from "@/constants/tableStyles";
import type { CashLikeDetailRow } from "./types";

defineOptions({ name: "CashLikeDetailTable" });

withDefaults(
  defineProps<{
    /** 类现金逐产品明细 */
    items: CashLikeDetailRow[];
    /** 合计（本金 + 收益，元）；缺省 = 不渲染页脚（账户详情页用卡面指标卡承担合计） */
    total?: number;
    loading?: boolean;
    /** 跨账户视图（全面盘点）才显示「归属账户」列 */
    showLedger?: boolean;
    /** 行内「到期回款」入口（全面盘点）；账户详情页的入口在区块标题行 */
    showAction?: boolean;
    emptyText?: string;
  }>(),
  {
    loading: false,
    showLedger: false,
    showAction: false,
    emptyText: "暂无数据"
  }
);

const emit = defineEmits<{
  /** 行内「到期回款」：宿主负责打开回款弹窗 */
  settle: [row: CashLikeDetailRow];
}>();

/**
 * 只有「逆回购 + 仍有在途本金」才可回款。
 * 货基没有到期（赎回走申购/赎回流水），本金已归零的逆回购再点也只会被后端拒。
 */
function canSettle(row: CashLikeDetailRow): boolean {
  return row.asset_type === "reverse_repo" && row.net_amount > 0;
}
</script>

<style scoped lang="scss">
.cash-like-footer {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  padding: 10px 12px;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.cash-like-footer__label {
  font-weight: 600;
  color: var(--text-primary);
}

.cash-like-footer__value {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.cash-like-footer__hint {
  color: var(--text-tertiary-ink);
}

/* 表头「在途本金」带 tooltip：加虚线提示可悬停，别让用户以为是普通文字 */
.cash-like-th {
  cursor: help;
  border-bottom: 1px dashed var(--text-tertiary-ink);
}

.cash-like-noop {
  color: var(--text-tertiary-ink);
}
</style>
