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
        <ProductDisplay
          :name="asRow(row).name"
          :symbol="asRow(row).symbol"
          :badge="
            marketBadgeOf({
              symbol: asRow(row).symbol,
              asset_type: asRow(row).type
            })
          "
        />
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
        <ImportStatusTag
          v-if="asRow(row).error"
          variant="danger"
          interactive
          :title="friendlyError(asRow(row).error)"
          :aria-label="`查看无法导入详情：${friendlyError(asRow(row).error)}`"
          @activate="openError(asRow(row))"
        >
          无法导入
        </ImportStatusTag>
        <ImportStatusTag v-else-if="asRow(row).is_duplicate" variant="info">
          本地已有
        </ImportStatusTag>
        <ImportStatusTag v-else variant="success">新增</ImportStatusTag>
      </template>
    </el-table-column>
  </el-table>

  <!-- 无法导入详情抽屉：表格里点「无法导入」打开。内容按「原因 → 原始字段 → 出口」
       三段组织，比旧 popover 的 340px 浮层好读；上游原始字段用 flowErrorCopy 的
       中文标签（就是用户在天天基金页面看到的业务类型/代码/基金/份额那套）。 -->
  <el-drawer
    v-model="errorDrawerOpen"
    :title="errorDrawerTitle"
    size="520px"
    direction="rtl"
    destroy-on-close
  >
    <template v-if="activeErrorRow">
      <section class="flow-error__section">
        <h3 class="flow-error__title">无法导入的原因</h3>
        <p class="flow-error__text">
          {{ friendlyError(activeErrorRow.error) }}
        </p>
      </section>
      <section
        v-if="rawEntries(activeErrorRow).length"
        class="flow-error__section"
      >
        <h3 class="flow-error__title">
          上游原始数据{{
            activeErrorRow.account_name
              ? `（${activeErrorRow.account_name}）`
              : ""
          }}
        </h3>
        <dl class="flow-error__raw">
          <template
            v-for="item in rawEntries(activeErrorRow)"
            :key="item.label"
          >
            <dt>{{ item.label }}</dt>
            <dd>{{ item.value }}</dd>
          </template>
        </dl>
      </section>
      <!-- 出口引导与方法并列：先重拉（成功率最高），仍失败才人工补录。文案紧贴按钮，
           不另起一段放远处——用户在按钮旁就能判断该点哪个。 -->
      <section class="flow-error__section flow-error__actions">
        <p class="flow-error__guide">
          先试「重新拉取这条」；若上游持续失败，再复制数据手动补录。
        </p>
        <div class="flow-error__actions-row">
          <el-button
            v-if="canRefresh(activeErrorRow)"
            type="primary"
            :loading="refreshingKey === activeErrorRow._key"
            @click="refreshOne(activeErrorRow)"
          >
            重新拉取这条
          </el-button>
          <el-button plain @click="copyRaw(activeErrorRow)"
            >复制原始数据</el-button
          >
          <el-button plain @click="goManualEntry(activeErrorRow)">
            去手动记账补录
          </el-button>
        </div>
      </section>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { marketBadgeOf } from "@/utils/marketBadge";
import ImportStatusTag from "@/views/asset/investment/import/components/ImportStatusTag.vue";
import { useEnumLabels } from "@/composables/useEnumLabels";
import { PRICE_PLACEHOLDER, formatPrice } from "@/utils/pricePrecision";
import {
  buildRawCopyText,
  buildRawEntries,
  friendlyError,
  type RawEntry as RawEntryOf
} from "./flowErrorCopy";
import { buildErrorPrefill, saveErrorPrefill } from "./errorPrefill";
import type { KeyedFlowRow } from "../mcpFlowTypes";

defineOptions({ name: "McpFlowPreviewTable" });

const props = defineProps<{
  rows: KeyedFlowRow[];
  checked: Set<string>;
  /** 正在重拉详情的行 key（由 composable 持有，避免 emit 无法回传 Promise 的问题） */
  refreshingKey: string;
  /** 最近一次重拉成功的行 key（成功后关闭抽屉，避免展示已被替换的旧错误行） */
  refreshedKey: string;
}>();

const emit = defineEmits<{
  toggle: [row: KeyedFlowRow];
  /** 本页全选 / 全不选 */
  "toggle-page": [value: boolean];
  /** 手动重拉这一笔的上游详情（天天基金错误行专用） */
  "refresh-detail": [row: KeyedFlowRow];
}>();

/** 只有带上游交易号的行能重拉（天天基金流水）；无交易号的错误行只能人工补录。 */
function canRefresh(row: KeyedFlowRow): boolean {
  return Boolean(row.raw?.tradeId);
}

function refreshOne(row: KeyedFlowRow): void {
  emit("refresh-detail", row);
}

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

type RawEntry = RawEntryOf;

/** 字段映射/过滤口径已抽到 flowErrorCopy.ts（可单测），这里只做行 → raw 的适配 */
function rawEntries(row: KeyedFlowRow): RawEntry[] {
  return buildRawEntries(row.raw);
}

/** P4 §2.3：原始数据复制为 TSV（键\t值），可贴 Excel / 备注核对 */
async function copyRaw(row: KeyedFlowRow): Promise<void> {
  const text = buildRawCopyText(rawEntries(row));
  if (text === null) {
    ElMessage.warning("该行没有可复制的原始数据");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success("已复制原始数据，可粘贴到备注核对");
  } catch {
    ElMessage.error("复制失败，请手动摘录");
  }
}

/** 无法导入详情抽屉：点状态列的「无法导入」打开，承载该行的原因与原始字段。 */
const errorDrawerOpen = ref(false);
const activeErrorRow = ref<KeyedFlowRow | null>(null);
const errorDrawerTitle = computed(() =>
  activeErrorRow.value
    ? `无法导入 · ${activeErrorRow.value.name || activeErrorRow.value.symbol || "这笔流水"}`
    : "无法导入"
);

function openError(row: KeyedFlowRow): void {
  activeErrorRow.value = row;
  errorDrawerOpen.value = true;
}

// 重拉成功那行的旧对象已被新预览替换：抽屉留着只会显示过期错误，直接关掉
watch(
  () => props.refreshedKey,
  key => {
    if (key && activeErrorRow.value?._key === key)
      errorDrawerOpen.value = false;
  }
);

const router = useRouter();

/**
 * 错误行 → 手动记账补录（设计 docs/design/error-row-prefill.md）。
 *
 * 只把「上游原始数据」写进一次性会话快照，不猜操作类型、不自动提交：
 * 错误行最常见的原因就是上游操作名未映射，前端再猜一遍 = 第二套口径。
 */
function goManualEntry(row: KeyedFlowRow): void {
  saveErrorPrefill(
    buildErrorPrefill({
      raw: row.raw,
      opName: String(row.raw?.opName ?? row.op_type ?? ""),
      ledgerId: row.ledger_id,
      symbol: row.symbol,
      name: row.name,
      tradeDate: row.trade_date,
      error: row.error
    }),
    window.sessionStorage
  );
  router.push("/investment/manual");
}
</script>

<style scoped>
/* 状态标签视觉已收敛到共享组件 ImportStatusTag（P4 §2.2），此处只留抽屉内部排版 */

.flow-error__section {
  padding-bottom: var(--space-3);
  margin-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}

.flow-error__section:last-child {
  padding-bottom: 0;
  margin-bottom: 0;
  border-bottom: 0;
}

.flow-error__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-small);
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

.flow-error__guide {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.flow-error__raw {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: var(--space-2);
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
}

.flow-error__raw dt {
  color: var(--text-secondary);
  white-space: nowrap;
}

.flow-error__raw dd {
  margin: 0;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.flow-error__actions-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
</style>
