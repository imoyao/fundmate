<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterLink } from "vue-router";
import BasisTip from "@/components/BasisTip/index.vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import type { ManagerProfileFund, ManagerProfileResult } from "@/api/products";
import { productRoute } from "@/utils/productIdentity";
import {
  bestReturnValueColor,
  fundsTruncated,
  signedPercentText,
  tenureSpan
} from "./mgrModel";

/**
 * 任职基金（#980 拆分，2026-12-23 表格化）。
 *
 * ## 为什么从「一列名称」改成表格
 *
 * 原来每行只有「名称 + 任期 + 已卸任」，右半屏整片空白——一个管 20 只基金的经理
 * 会渲染成一长条只有左半边的列表，信息密度极低。改成表格后同一屏能读出
 * 「哪只、管了多久、近1月/近3月/近1年怎么样」，右侧空间才用上。
 *
 * ## 区间收益的取数口径（后端 `manager_fund_returns`）
 *
 * 取自 `fund_risk_metrics` 的最新一行（`daily_worth` 的可复现派生投影），
 * 数值本身就是百分数（2.5 = +2.50%）；缺失为 `null` ⇒ 显示「—」。
 * **不要在这里乘 100**（`ratePercentText` 是小数口径，两者别混用）。
 *
 * ## 折叠
 *
 * 默认只显示 {@link PREVIEW_COUNT} 条：经理动辄十几二十只，全展会把下面「前十大重仓」
 * 挤到两屏之外。折叠是**纯前端**的（后端 `fund_limit` 仍限制总数），
 * 故展开按钮只在「返回条数 > 预览条数」时出现。
 *
 * ## 稀疏数据（2026-12-30）
 *
 * 实测有经理 20 只基金里类型 / 规模 / 仓位 / 区间收益几乎全缺，展开后是一整面「—」。
 * 列不删（横向可比是这几列存在的理由），改为三处收敛：
 * - 空值「—」降到辅助文字级（`.is-empty`），有值的格子自然浮出来；
 * - 展开态表内滚动（{@link EXPANDED_MAX_HEIGHT}），不再把 20 行铺满两屏
 *   （与交易流水 / 持仓明细同一上限）；
 * - 表尾只剩一行：文字链「展开 / 收起」+ 截断说明，不再并排两枚药丸。
 */

const PREVIEW_COUNT = 5;

/** 展开态表内滚动的高度上限（px），与 ProductTransactionSection / 持仓明细同值 */
const EXPANDED_MAX_HEIGHT = 420;

const props = defineProps<{
  profile: ManagerProfileResult;
}>();

const expanded = ref(false);

/** 截断口径：后端 fund_limit 截断，与前端折叠是两件事，提示语分开写 */
const truncatedByBackend = computed(() => fundsTruncated(props.profile));

const canFold = computed(() => props.profile.funds.length > PREVIEW_COUNT);

/**
 * 展开按钮文案。未被后端截断时给总数（「展开全部 20 只」与全站折叠表同一写法）；
 * 被截断时「全部」会与旁边「共 30 只」自相矛盾，改说还有多少只没显示。
 */
const toggleText = computed(() => {
  if (expanded.value) return "收起";
  return truncatedByBackend.value
    ? `展开其余 ${props.profile.funds.length - PREVIEW_COUNT} 只`
    : `展开全部 ${props.profile.funds.length} 只`;
});

const visibleFunds = computed<ManagerProfileFund[]>(() => {
  const funds = props.profile.funds;
  return expanded.value || !canFold.value
    ? funds
    : funds.slice(0, PREVIEW_COUNT);
});

const DASH = "—";

/**
 * 现状两列的口径说明（表头 ⓘ 悬停，不铺页脚正文）：
 * 两个规模源不等价、0 仓位是真实值，用户看到「—」或报告期标签时需要能追溯，
 * 但解释性文字常驻页脚会污染页面，故拆到各自表头的 BasisTip。
 */
const SCALE_BASIS =
  "规模为当前估算（份额×净值），无估算时用最近季报期末净资产并标报告期。";
const POSITION_BASIS =
  "股票仓位为最近披露期，未披露显示「—」（债基 0% 是真实值）。";

function periodText(v: number | null | undefined): string {
  return v == null ? DASH : signedPercentText(v, 2);
}

function periodColor(v: number | null | undefined): string | undefined {
  return bestReturnValueColor(v);
}

/**
 * 「现状」三列的文案（#4040）：
 * - 类型没有就显示「—」，**不猜**（按名称解析基金类型会出错，且无法复核）；
 * - 规模优先当前估算（无报告期），退到季报时把报告期贴在数字后面——
 *   两个源实测差 2~15%，混成一个无出处的数字等于编造；
 * - 仓位 `0` 是真实值（债基实测 0.0），只有 `null` 才是未披露。
 */
function typeText(f: ManagerProfileFund): string {
  return f.fund_type || DASH;
}

function scaleText(f: ManagerProfileFund): string {
  const v = f.scale;
  if (v == null) return DASH;
  return `${v.toFixed(2)}亿`;
}

function scaleNote(f: ManagerProfileFund): string {
  // 估算口径没有报告期，不标注；季报口径标「季报 YYYY-MM」
  return f.scale != null && f.scale_as_of
    ? `季报${f.scale_as_of.slice(0, 7)}`
    : "";
}

function positionText(f: ManagerProfileFund): string {
  const v = f.equity_position;
  return v == null ? DASH : `${v.toFixed(2)}%`;
}

function positionNote(f: ManagerProfileFund): string {
  return f.equity_position != null && f.equity_position_period
    ? f.equity_position_period
    : "";
}

/** 任期跨度 + 时长，缺起始日整段不渲染（不显示「— ~ —」） */
function tenureCell(f: ManagerProfileFund): string {
  if (!f.start_date) return DASH;
  return tenureSpan(f.start_date, f.end_date) ?? DASH;
}
</script>

<template>
  <div v-if="profile.funds.length" class="mgr-section__funds">
    <h4 class="mgr-section__subtitle">任职基金</h4>
    <!-- table-col-allow: 基金与任期是弹性列（min-width 分摊余量），类型/规模/仓位为字面量宽；
         收益三列由 v-for 展开，列数与合计随常量走，故不在此写死数字 -->
    <el-table
      :data="visibleFunds"
      size="small"
      row-key="fund_code"
      class="mgr-section__table"
      :max-height="expanded ? EXPANDED_MAX_HEIGHT : undefined"
    >
      <el-table-column label="基金" min-width="180">
        <template #default="{ row }">
          <RouterLink
            class="mgr-section__fund-link"
            :to="productRoute({ assetType: 'fund', symbol: row.fund_code })"
          >
            <!-- 本表只列基金，不再给每行贴「基金」类型标签（同一张表里重复 20 次） -->
            <ProductDisplay :name="row.name" :symbol="row.fund_code" compact />
          </RouterLink>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="84">
        <template #default="{ row }">
          <span
            class="mgr-section__fund-type"
            :class="{ 'is-empty': !row.fund_type }"
            >{{ typeText(row as ManagerProfileFund) }}</span
          >
        </template>
      </el-table-column>
      <el-table-column label="任期" min-width="140">
        <template #default="{ row }">
          <span
            class="mgr-section__fund-tenure"
            :class="{ 'is-empty': !row.start_date }"
            >{{ tenureCell(row as ManagerProfileFund) }}</span
          >
          <span
            v-if="row.tenure_display"
            class="mgr-section__fund-tenure-length"
          >
            {{ row.tenure_display.text }}
          </span>
          <!-- 在任标记以 F10 任期为准：东财全量表把已卸任者仍列为现任；
               null = 任期未回填（未知），不当作在任也不标「已卸任」 -->
          <span
            v-if="row.is_active === false"
            class="mgr-section__badge mgr-section__badge--muted"
          >
            已卸任
          </span>
        </template>
      </el-table-column>
      <!-- 现状两列（#4040）：横向一眼比「谁大、谁更满仓」，是逐只有没有可比性的关键；
           口径说明走表头 ⓘ 悬停，不铺页脚正文 -->
      <el-table-column label="规模" align="right" width="96">
        <template #header>
          <span class="mgr-section__fund-head">
            规模
            <BasisTip :text="SCALE_BASIS" aria-label="规模口径说明" />
          </span>
        </template>
        <template #default="{ row }">
          <span
            class="mgr-section__fund-num"
            :class="{ 'is-empty': row.scale == null }"
            >{{ scaleText(row as ManagerProfileFund) }}</span
          >
          <span
            v-if="scaleNote(row as ManagerProfileFund)"
            class="mgr-section__fund-asof"
          >
            {{ scaleNote(row as ManagerProfileFund) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="股票仓位" align="right" width="88">
        <template #header>
          <span class="mgr-section__fund-head">
            股票仓位
            <BasisTip :text="POSITION_BASIS" aria-label="股票仓位口径说明" />
          </span>
        </template>
        <template #default="{ row }">
          <span
            class="mgr-section__fund-num"
            :class="{ 'is-empty': row.equity_position == null }"
            >{{ positionText(row as ManagerProfileFund) }}</span
          >
          <span
            v-if="positionNote(row as ManagerProfileFund)"
            class="mgr-section__fund-asof"
          >
            {{ positionNote(row as ManagerProfileFund) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column
        v-for="col in [
          { key: 'ret_1m', label: '近1月' },
          { key: 'ret_3m', label: '近3月' },
          { key: 'ret_1y', label: '近1年' }
        ] as const"
        :key="col.key"
        :label="col.label"
        align="right"
        width="92"
      >
        <template #default="{ row }">
          <span
            class="mgr-section__fund-ret"
            :class="{ 'is-empty': row[col.key] == null }"
            :style="
              periodColor(row[col.key])
                ? { color: periodColor(row[col.key]) }
                : undefined
            "
          >
            {{ periodText(row[col.key]) }}
          </span>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="canFold || truncatedByBackend" class="mgr-section__fund-foot">
      <button
        v-if="canFold"
        type="button"
        class="mgr-section__fund-toggle"
        :aria-expanded="expanded"
        @click="expanded = !expanded"
      >
        {{ toggleText }}
        <IconifyIconOffline
          icon="ep:arrow-down"
          class="mgr-section__fund-chevron"
          aria-hidden="true"
        />
      </button>
      <!-- 后端 fund_limit 截断：与前端折叠是两件事，这句只说「名单不完整」 -->
      <p v-if="truncatedByBackend" class="mgr-section__fund-truncated">
        共 {{ profile.fund_count }} 只，当前仅返回前
        {{ profile.funds.length }} 只。
      </p>
    </div>
  </div>
  <p v-else class="mgr-section__hint">暂无关联的任职基金</p>
</template>

<style lang="scss" scoped>
@use "./mgr-base";

/* 表尾一行：动作在前、状态在后，同为小字——不再用「品牌药丸 + 灰底块」并排 */
.mgr-section__fund-foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  align-items: center;
  margin-top: var(--space-2);
}

/* 文字链形态，与 ProductHoldingSection 的「展开全部 N 只」同一语言 */
.mgr-section__fund-toggle {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  padding: 0;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--brand-ink);
  cursor: pointer;
  background: none;
  border: 0;

  &:hover {
    text-decoration: underline;
  }

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
    border-radius: var(--radius-xs);
  }
}

.mgr-section__fund-chevron {
  font-size: var(--text-label);
  transition: transform 150ms ease;
}

.mgr-section__fund-toggle[aria-expanded="true"] .mgr-section__fund-chevron {
  transform: rotate(180deg);
}

.mgr-section__fund-truncated {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* 表头文字 + 口径问号：inline-flex 让二者垂直居中，对齐右对齐的列头 */
.mgr-section__fund-head {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
}

.mgr-section__fund-ret {
  font-variant-numeric: tabular-nums;
}

.mgr-section__fund-type,
.mgr-section__fund-num {
  font-size: var(--text-small);
  color: var(--text-secondary);
}

/* 空值「—」降到辅助文字级：稀疏表里一整面「—」不再与真实数字同重，
   有值的格子自然浮出来（色值必须是 -ink 文字级，design.md 中性文字色） */
.mgr-section__fund-type,
.mgr-section__fund-num,
.mgr-section__fund-ret,
.mgr-section__fund-tenure {
  &.is-empty {
    color: var(--text-tertiary-ink);
  }
}

.mgr-section__fund-num {
  font-variant-numeric: tabular-nums;
}

/* 报告期标签（「季报2026-09」/「2026Q3」）：与数字同行、更小更浅，不抢数字 */
.mgr-section__fund-asof {
  margin-left: var(--space-1);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
