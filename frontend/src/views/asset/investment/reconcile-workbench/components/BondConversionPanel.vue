<template>
  <!-- #3644：可转债转股（债 withdraw + 股 deposit）在导入时按普通流水落库，
       债腿记市值、股腿记转股价，两条腿的差额凭空变成现金，后续卖出还会把
       「买债时付的溢价」记成盈利。口径已在 #3607 定为账面价值结转，但入口只有 CLI；
       这里给用户一张待确认卡：是转股就结转，不是就记下来别再问。 -->
  <section class="bond-conv" aria-label="可转债转股待确认">
    <button
      type="button"
      class="bond-conv__toggle"
      :aria-expanded="open"
      @click="toggle"
    >
      <span v-if="loadError">转股候选没能加载</span>
      <span v-else
        >还有
        {{ candidates.length }} 对流水像「可转债转股」，确认后成本才会结转</span
      >
      <span class="bond-conv__toggle-action">
        {{ open ? "收起" : "去确认" }}
      </span>
    </button>

    <template v-if="open">
      <p v-if="loadError" class="bond-conv__hint">
        {{ loadError }}
        <el-button size="small" @click="load">重试</el-button>
      </p>

      <ul v-else-if="candidates.length > 0" class="bond-conv__list">
        <ReconCard
          v-for="item in candidates"
          :key="item.pair_key"
          tag="li"
          class="bond-conv__row"
        >
          <div class="bond-conv__row-title">
            <div class="bond-conv__pair">
              <ReconProductDisplay :product="bondProductOf(item)" />
              <span class="bond-conv__arrow">→</span>
              <ReconProductDisplay :product="stockProductOf(item)" />
            </div>
            <el-tag v-if="item.day" type="info" size="small">
              {{ item.day }}
            </el-tag>
          </div>

          <dl class="bond-conv__facts">
            <div class="bond-conv__fact">
              <dt>转出</dt>
              <dd>{{ formatShares(item.bond_quantity) }} 张</dd>
            </div>
            <div class="bond-conv__fact">
              <dt>转入</dt>
              <dd>{{ formatShares(item.stock_quantity) }} 股</dd>
            </div>
            <div class="bond-conv__fact">
              <dt>债腿金额</dt>
              <dd>
                {{ formatCents(item.bond_amount_before_cents) }}
                <span class="bond-conv__arrow">→</span>
                {{ formatCents(item.bond_amount_after_cents) }}
              </dd>
            </div>
            <div class="bond-conv__fact">
              <dt>碎股现金</dt>
              <dd>{{ formatCents(item.fractional_cash_cents) }}</dd>
            </div>
          </dl>

          <p v-if="item.downstream.length > 0" class="bond-conv__note">
            该正股之后有
            {{ item.downstream.length }} 笔卖出，结转后已实现合计减少
            {{
              formatCents(item.delta_cents)
            }}（按份额摊，总额严格等于成本差）。
          </p>

          <div class="bond-conv__actions">
            <el-button
              type="primary"
              size="small"
              plain
              :loading="applyingKey === item.pair_key"
              :disabled="busy"
              @click="confirmApply(item)"
            >
              是转股，按账面成本结转
            </el-button>
            <el-button
              size="small"
              :disabled="busy"
              @click="markNotConversion(item)"
            >
              不是转股，别再提示
            </el-button>
          </div>
        </ReconCard>
      </ul>

      <div v-if="ignored.length > 0" class="bond-conv__ignored">
        <button
          type="button"
          class="bond-conv__ignored-toggle"
          :aria-expanded="ignoredOpen"
          @click="ignoredOpen = !ignoredOpen"
        >
          已忽略 {{ ignored.length }} 对{{
            ignoredOpen ? "（收起）" : "（可撤销）"
          }}
        </button>
        <ul v-if="ignoredOpen" class="bond-conv__ignored-list">
          <li
            v-for="row in ignored"
            :key="row.id"
            class="bond-conv__ignored-row"
          >
            <span class="bond-conv__ignored-pair">
              <ReconProductDisplay :product="bondProductOf(row)" />
              <span class="bond-conv__arrow">→</span>
              <ReconProductDisplay :product="stockProductOf(row)" />
              <span v-if="row.day" class="bond-conv__ignored-day">
                {{ formatDate(row.day) }}
              </span>
            </span>
            <el-button size="small" :disabled="busy" @click="undoIgnore(row)">
              撤销
            </el-button>
          </li>
        </ul>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import type {
  BondConversionCandidate,
  BondConversionIgnore
} from "@/api/reconciliation";
import { formatDate } from "@/utils/date";
import { reconProductOf } from "../utils/reconProduct";
import { formatCents, formatShares } from "../composables/useBondConversion";
import ReconCard from "./ReconCard.vue";
import ReconProductDisplay from "./ReconProductDisplay.vue";

defineOptions({ name: "BondConversionPanel" });

defineProps<{
  candidates: BondConversionCandidate[];
  ignored: BondConversionIgnore[];
  loadError: string;
  applyingKey: string | null;
  busy: boolean;
}>();

/** 面板只负责展示；状态与写操作由页面级 composable 持有。 */
const emit = defineEmits<{
  (e: "toggle"): void;
  (e: "load"): void;
  (e: "confirm", item: BondConversionCandidate): void;
  (e: "not-conversion", item: BondConversionCandidate): void;
  (e: "undo-ignore", row: BondConversionIgnore): void;
}>();

const open = defineModel<boolean>("open", { default: false });
const ignoredOpen = defineModel<boolean>("ignoredOpen", { default: false });

function toggle(): void {
  emit("toggle");
}

function load(): void {
  emit("load");
}

function confirmApply(item: BondConversionCandidate): void {
  emit("confirm", item);
}

function markNotConversion(item: BondConversionCandidate): void {
  emit("not-conversion", item);
}

function undoIgnore(row: BondConversionIgnore): void {
  emit("undo-ignore", row);
}

type BondPair = BondConversionCandidate | BondConversionIgnore;

function bondProductOf(item: BondPair) {
  return reconProductOf(item.bond_symbol, item.bond_name);
}

function stockProductOf(item: BondPair) {
  return reconProductOf(item.stock_symbol, item.stock_name);
}
</script>

<style scoped>
.bond-conv {
  padding: var(--space-3) var(--space-standard);
  margin-bottom: var(--space-standard);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-left: 3px solid var(--color-warning);
  border-radius: var(--radius-md);
}

.bond-conv__toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 0;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
  cursor: pointer;
  background: none;
  border: 0;
}

.bond-conv__toggle-action {
  font-size: var(--text-label);
  color: var(--color-primary);
}

.bond-conv__desc,
.bond-conv__note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.bond-conv__hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bond-conv__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.bond-conv__row {
  list-style: none;
}

.bond-conv__row-title {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.bond-conv__pair {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
}

.bond-conv__arrow {
  margin: 0 var(--space-1);
  color: var(--text-tertiary);
}

.bond-conv__facts {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin: var(--space-2) 0 0;
}

.bond-conv__fact {
  display: flex;
  gap: var(--space-1);
  font-size: var(--text-label);
}

.bond-conv__fact dt {
  color: var(--text-tertiary);
}

.bond-conv__fact dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.bond-conv__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  justify-content: flex-end;
  margin-top: var(--space-2);
}

.bond-conv__actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.bond-conv__ignored {
  margin-top: var(--space-3);
}

.bond-conv__ignored-toggle {
  padding: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: 0;
}

.bond-conv__ignored-list {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.bond-conv__ignored-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-1) 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bond-conv__ignored-pair {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
}

.bond-conv__ignored-day {
  margin-left: var(--space-2);
  color: var(--text-tertiary);
}
</style>
