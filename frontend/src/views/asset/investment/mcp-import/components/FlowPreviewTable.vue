<!--
  流水预览表（#3326）：一行一笔待导入／已存在／无法导入的流水。

  从 FlowSyncDialog 拆出来，只因为 400 行门禁：这个组件的职责是「渲染 + 勾选」，
  分页、拉取、提交都在外壳里。勾选状态由外壳持有（跨页要保留），本组件只报告
  「哪一行被点了」与「本页全选」，不自己做决定。
-->
<template>
  <el-table
    :data="rows"
    size="small"
    max-height="400"
    class="flow-table"
    empty-text="这段时间没有可导入的流水"
  >
    <el-table-column width="44">
      <template #header>
        <el-checkbox
          :model-value="allChecked"
          :indeterminate="indeterminate"
          :disabled="!checkable.length"
          @change="onTogglePage"
        />
      </template>
      <template #default="{ row }">
        <el-checkbox
          :model-value="checked.has(asRow(row)._key)"
          :disabled="Boolean(asRow(row).error)"
          @change="emit('toggle', asRow(row))"
        />
      </template>
    </el-table-column>
    <el-table-column label="日期" width="96" prop="trade_date" />
    <!-- 弹性列 ≥2（标的 / 单价）：其余列内容长度固定，用字面量 width。
         老版「3500 @ 0.9600」一列又长又难扫读，拆开后数量右对齐、单价按资产类型取精度 -->
    <el-table-column label="标的" min-width="160">
      <template #default="{ row }">
        <!-- 产品列走全站统一的 ProductDisplay（名称 + # 代码 + 类型），
             别在这里手抄一套「代码在上、名称在下」的结构：同一个标的在流水、
             持仓、账本明细里必须是同一种长相。 -->
        <ProductDisplay :name="asRow(row).name" :symbol="asRow(row).symbol" />
      </template>
    </el-table-column>
    <el-table-column label="方向" width="64">
      <template #default="{ row }">
        {{ opLabel(asRow(row).op_type) }}
      </template>
    </el-table-column>
    <el-table-column label="数量" width="84" align="right">
      <template #default="{ row }">
        {{ asRow(row).quantity || PRICE_PLACEHOLDER }}
      </template>
    </el-table-column>
    <el-table-column label="单价" min-width="90" align="right">
      <template #default="{ row }">
        {{ priceText(asRow(row)) }}
      </template>
    </el-table-column>
    <el-table-column label="金额" width="104" align="right">
      <template #default="{ row }">
        <span :title="amountHint(asRow(row))">{{
          money(asRow(row).amount)
        }}</span>
      </template>
    </el-table-column>
    <el-table-column label="状态" width="92">
      <template #default="{ row }">
        <el-popover
          v-if="asRow(row).error"
          trigger="click"
          placement="top-start"
          :width="300"
          popper-class="flow-error-popper"
        >
          <template #reference>
            <button
              type="button"
              class="flow-state is-err"
              :title="asRow(row).error || undefined"
              :aria-label="`无法导入：${asRow(row).error}`"
            >
              无法导入
            </button>
          </template>
          <p class="flow-error__title">无法导入的原因</p>
          <p class="flow-error__text">{{ asRow(row).error }}</p>
        </el-popover>
        <span v-else-if="asRow(row).is_duplicate" class="flow-state is-dup">
          本地已有
        </span>
        <span v-else class="flow-state is-new">新增</span>
      </template>
    </el-table-column>
  </el-table>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { useEnumLabels } from "@/composables/useEnumLabels";
import { PRICE_PLACEHOLDER, formatPrice } from "@/utils/pricePrecision";
import type { KeyedFlowRow } from "../mcpFlowTypes";

defineOptions({ name: "McpFlowPreviewTable" });

const props = defineProps<{
  rows: KeyedFlowRow[];
  checked: Set<string>;
}>();

const emit = defineEmits<{
  toggle: [row: KeyedFlowRow];
  /** 本页全选 / 全不选 */
  "toggle-page": [value: boolean];
}>();

const { ensure } = useEnumLabels();
const opLabels = ref<Record<string, string>>({});

onMounted(async () => {
  const enums = await ensure();
  opLabels.value = enums?.op_type_labels ?? {};
});

/** el-table 的插槽行类型是 DefaultRow（不含业务字段）：收窄集中在一处 */
function asRow(row: unknown): KeyedFlowRow {
  return row as KeyedFlowRow;
}

/**
 * 可勾选 = 能落库的行。
 * 「本地已有」也允许勾（用户可能就是要再记一笔，比如上游按天汇总而我们按笔），
 * 只有错误行彻底禁用 —— 它连字段都不完整，导进去只会污染账本。
 */
const checkable = computed(() => props.rows.filter(row => !row.error));

const allChecked = computed(
  () =>
    checkable.value.length > 0 &&
    checkable.value.every(row => props.checked.has(row._key))
);

const indeterminate = computed(
  () =>
    !allChecked.value &&
    checkable.value.some(row => props.checked.has(row._key))
);

function onTogglePage(value: boolean): void {
  emit("toggle-page", Boolean(value));
}

function opLabel(code: string): string {
  return opLabels.value[code] || code || "—";
}

function money(value: number): string {
  return value ? `¥${Number(value).toFixed(2)}` : "—";
}

/** 金额列显示「—」的两种含义差很远：股份划转本来没有成交金额，缺失才是问题 */
function amountHint(row: KeyedFlowRow): string {
  if (row.amount) return "";
  if (row.op_type === "deposit" || row.op_type === "withdraw") {
    return "股份划转只有份额、没有成交金额，成本按单价计";
  }
  return "上游这一行没有金额";
}

/** 现金类（派息/缴税）在上游没有价格，显示「—」而不是 `0.0000`。
 *
 * 价格位数走 `formatPrice`（股票 2 位 / 基金净值 4 位），别在这里写死 toFixed。
 */
function priceText(row: KeyedFlowRow): string {
  return row.price ? formatPrice(row.price, row.type) : PRICE_PLACEHOLDER;
}
</script>

<style scoped>
.flow-state {
  font-size: var(--text-label);
}

.flow-state.is-new {
  color: var(--color-success);
}

.flow-state.is-dup {
  color: var(--text-secondary);
}

.flow-state.is-err {
  padding: 0;
  font: inherit;
  color: var(--color-danger-ink);
  text-decoration: underline dotted;
  text-underline-offset: 2px;
  cursor: pointer;
  background: none;
  border: 0;

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}

.flow-error__title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.flow-error__text {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}
</style>
