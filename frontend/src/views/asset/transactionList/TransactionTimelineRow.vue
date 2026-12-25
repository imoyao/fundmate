<script setup lang="ts">
/**
 * 流水线视图的**一行**（流水页重设计 §三 / §五）。
 *
 * 从 `TransactionTimelineView.vue` 拆出（`check_vue_size.mjs` 的 400 行门禁）。拆的
 * 依据不是行数而是职责：视图负责「按月分组 + 折叠 + 触底加载」，这一行负责「一笔
 * 流水怎么读」——三态胶囊、账户胶囊、金额方向、状态声量全在这里，改口径只改一处。
 *
 * ## 两条口径要点
 *
 * - **金额带 ± 但不染色**：± 回答「钱进还是钱出」，不是涨跌。染红绿会把「卖出一笔
 *   换回现金」读成「亏了」，而这个误解在流水页最致命（用户是来对账的）。
 * - **已清仓不打灰**：清仓不是删除。整行灰度会让金额一起变淡，正好毁掉对账要看的数。
 */
import { computed } from "vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import TransactionAccountCell from "@/components/TransactionTable/TransactionAccountCell.vue";
import MigrationNoteTag from "@/components/TransactionTable/MigrationNoteTag.vue";
import {
  CLEARED_BADGE_TITLE,
  displayTypeOf,
  isConversionRow,
  isSellRow,
  parseMigrationNote,
  positionStateOf,
  statusTone,
  typeClassOf,
  typeLabelOf,
  type TransactionRow
} from "@/components/TransactionTable/model";
import { formatDate } from "@/utils/date";
import { txnStatusLabel } from "@/utils/transactionStatus";
import { signedAmount, timelineDotClass } from "./transactionListModel";
import type { TransactionRecord } from "@/api/transactions";

const props = defineProps<{
  txn: TransactionRecord;
  /** 正在定位轮次的行 id：只有这一行转 loading */
  resolvingId?: number | null;
  /** 行级编辑置灰判据（未归账本），与表格视图同一份 */
  editDisabledReason?: (row: TransactionRecord) => string;
}>();

const emit = defineEmits<{
  edit: [row: TransactionRecord];
  delete: [row: TransactionRecord];
  cycle: [row: TransactionRecord];
}>();

/** 空串 = 可编辑；非空 = 置灰原因（tooltip 与 disabled 共用） */
const editBlocked = computed(() => props.editDisabledReason?.(props.txn) ?? "");

/** 账户 / 状态单元格共用 `TransactionRow` 口径（与表格视图完全同一份实现） */
const row = computed<TransactionRow>(() => ({
  ...props.txn,
  symbol: props.txn.symbol ?? undefined
}));

const cleared = computed(() => positionStateOf(row.value) === "cleared");

/** 卖出行才给「所属轮次」入口（判据与表格视图同一份：`model.isSellRow`） */
const showCycleEntry = computed(() => isSellRow(row.value));

/**
 * 转换的转出 / 转入是**内部划转**，不是现金进出：显示金额但不能带 ±
 * （带符号会被读成「卖了一笔换回现金」，正是用户反馈的对账困惑）。
 * 退款腿是真实现金入账，保留 +。
 */
const showAmountSign = computed(
  () => !(isConversionRow(row.value) && row.value.conversion?.role !== "refund")
);

const amountValue = computed(() => {
  const value = signedAmount(props.txn);
  return showAmountSign.value ? value : Math.abs(value);
});

/** 备注是否为「系统迁移占位」：是则渲染安静徽标 + 人话，否则原样显示 */
const noteView = computed(() => parseMigrationNote(props.txn.notes));

/** 月内只显示「月-日」：年份已在月头，行内再印一遍是重复信息 */
const dayText = computed(() => {
  const day = formatDate(props.txn.trade_date || props.txn.confirm_date || "");
  return day ? day.slice(5) : "--";
});
</script>

<template>
  <li class="txn-row">
    <span
      class="txn-row__dot"
      :class="timelineDotClass(displayTypeOf(row))"
      aria-hidden="true"
    />
    <span class="txn-row__date">{{ dayText }}</span>
    <span class="txn-row__type" :class="typeClassOf(row)">{{
      typeLabelOf(row)
    }}</span>
    <span class="txn-row__asset">
      <span class="txn-row__name">{{ txn.position_name }}</span>
      <span v-if="cleared" class="txn-row__badge" :title="CLEARED_BADGE_TITLE"
        >已清仓</span
      >
      <span v-if="txn.notes" class="txn-row__notes">
        <MigrationNoteTag v-if="noteView.isMigration" :note="noteView" />
        <template v-else>{{ txn.notes }}</template>
      </span>
    </span>
    <span class="txn-row__account">
      <TransactionAccountCell :row="row" />
    </span>
    <span class="txn-row__amount">
      <MoneyDisplay
        :value="amountValue"
        :show-sign="showAmountSign"
        :auto-color="false"
        size="sm"
      />
    </span>
    <span class="txn-status" :class="`txn-status--${statusTone(txn.status)}`">{{
      txnStatusLabel(txn.status)
    }}</span>
    <!-- 行内操作：hover 淡入，键盘 focus 与触屏常驻兜底（与表格同一规范）。
         「轮次」只出现在卖出行——点开这一轮怎么赚的；买入笔所属的轮次要等它
         卖出后才存在，做成入口只会换来一句「未归入任何轮次」。 -->
    <span class="txn-row__actions">
      <el-button
        v-if="showCycleEntry"
        text
        size="small"
        :loading="resolvingId === txn.id"
        @click="emit('cycle', txn)"
        >轮次</el-button
      >
      <el-tooltip
        :disabled="!editBlocked"
        :content="editBlocked"
        placement="top"
      >
        <span class="txn-row__action-slot">
          <el-button
            text
            size="small"
            :disabled="!!editBlocked"
            @click="emit('edit', txn)"
            >编辑</el-button
          >
        </span>
      </el-tooltip>
      <el-button text size="small" type="danger" @click="emit('delete', txn)"
        >删除</el-button
      >
    </span>
  </li>
</template>

<style scoped>
/* 行内顺序：圆点 │ 日期 │ 类型 │ 资产 │ 账户 │ 金额 │ 状态。
   用 flex + 金额 `margin-left:auto` 右对齐：账户紧贴资产列左侧（不再被贪吃的 1fr 资产列
   挤到右侧），金额 / 状态恒右对齐、跨行对齐便于扫读。
   字号按设计 §二 字阶：行内主信息 14/500、元信息 13/400（不引入第四档）。
   行高用 padding 撑出呼吸感，不靠压缩行内信息。 */
.txn-row {
  position: relative;
  display: flex;
  flex-wrap: nowrap;
  gap: var(--space-2);
  align-items: center;
  padding: 11px var(--space-compact);
  font-size: var(--text-small);
}

.txn-row:hover {
  background: var(--bg-soft);
}

.txn-row__dot {
  display: inline-flex;
  flex: 0 0 8px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot-buy {
  background: var(--color-rise-ink);
}

.dot-sell {
  background: var(--color-fall-ink);
}

.dot-dividend {
  background: var(--color-warning-ink);
}

.dot-deposit {
  background: var(--color-info-ink);
}

.dot-withdraw,
.dot-default {
  background: var(--text-tertiary-ink);
}

/* 转换：内部划转，没有涨跌语义 → 中性色（与买入红 / 卖出绿明确区分） */
.dot-convert {
  background: var(--color-info-ink);
}

.txn-row__date {
  flex: 0 0 auto;
  width: 52px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

.txn-row__type {
  flex: 0 0 auto;

  /* 4 字类型（转换转出 / 转换转入）要完整显示，56px 会截断 */
  width: 64px;
  font-weight: 500;
  white-space: nowrap;
}

.txn-row__asset {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: nowrap;
  gap: 2px 6px;
  align-items: baseline;
  min-width: 0;
  max-width: 46%;
}

.txn-row__name {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
  white-space: nowrap;
}

.txn-row__notes {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  white-space: nowrap;
}

/* 已清仓：安静的胶囊（软底 + 次要字色），不是警告色 */
.txn-row__badge {
  flex: 0 0 auto;
  padding: 1px 6px;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  white-space: nowrap;
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
}

.txn-row__account {
  flex: 0 0 auto;
  max-width: 180px;
  overflow: hidden;
  font-size: var(--text-small);
  white-space: nowrap;
}

/* 金额右对齐、且用 margin-left:auto 把账户/金额/状态整组推到最右——
   账户因此紧贴资产列左侧，中间的空白被收掉（不再被 1fr 资产列挤到 72% 处）。 */
.txn-row__amount {
  flex: 0 0 auto;
  width: 108px;
  margin-left: auto;
  overflow: hidden;
  text-align: right;
  white-space: nowrap;
}

/* 状态：与表格同一套声量语义（成功静默、只有异常态出声） */
.txn-status {
  flex: 0 0 auto;
  width: 56px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
  text-align: right;
  white-space: nowrap;
}

.txn-status--danger {
  color: var(--color-danger-ink);
}

.txn-status--warning {
  color: var(--color-warning-ink);
}

.txn-status--outline {
  padding: 0 5px;
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

/* 类型色：**-ink 档**（原值作文字 3.86:1 / 2.0:1，白底不达 AA）。
   涨跌色只属于方向列，金额列一律墨色。 */
.txn-type--rise {
  color: var(--color-rise-ink);
}

.txn-type--fall {
  color: var(--color-fall-ink);
}

.txn-type--info {
  color: var(--color-info);
}

/* 行内操作组（轮次 / 编辑）hover 淡入（与表格同一规范）：鼠标设备默认隐藏，
   键盘 focus 与触屏常驻兜底（`guard_a11y_interaction` 规则 3）。 */
.txn-row__actions {
  position: absolute;
  top: 50%;
  right: var(--space-compact);
  display: inline-flex;
  gap: 2px;
  align-items: center;
  padding-left: 8px;
  background: linear-gradient(to right, transparent, var(--bg-soft) 20%);
  opacity: 0;
  transform: translateY(-50%);
  transition: opacity 200ms ease-out;
}

/* 置灰按钮的 tooltip 触发层：与按钮同尺寸的透明 span（同 TransactionActionsCell） */
.txn-row__action-slot {
  display: inline-flex;
}

.txn-row:hover .txn-row__actions {
  opacity: 1;
}

.txn-row__actions:focus-within {
  opacity: 1;
}

@media (hover: none) {
  .txn-row__actions {
    position: static;
    background: none;
    opacity: 1;
    transform: none;
  }
}
</style>
