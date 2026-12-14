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
      <span>
        <template v-if="loading">正在检查转股候选…</template>
        <template v-else-if="candidates.length === 0"
          >没有待确认的转股</template
        >
        <template v-else>
          还有
          {{ candidates.length }} 对流水像「可转债转股」，确认后成本才会结转
        </template>
      </span>
      <span
        v-if="candidates.length > 0 || ignored.length > 0"
        class="bond-conv__toggle-action"
      >
        {{ open ? "收起" : "去确认" }}
      </span>
    </button>

    <template v-if="open">
      <p class="bond-conv__desc">
        转股不是卖出：转债的账面成本应当原样承接到正股上，转换当天不产生盈亏。
        若按「卖出 +
        买入」记账，两腿差额会凭空变成现金、后续卖出还会把买债时付的溢价记成盈利。
      </p>

      <p v-if="loadError" class="bond-conv__hint">
        {{ loadError }}
        <el-button size="small" text @click="load">重试</el-button>
      </p>

      <ul v-else-if="candidates.length > 0" class="bond-conv__list">
        <li
          v-for="item in candidates"
          :key="item.pair_key"
          class="bond-conv__row"
        >
          <div class="bond-conv__row-title">
            <span class="bond-conv__pair">
              {{ reconGroupTitle(item.bond_symbol, item.bond_name) }}
              <span class="bond-conv__arrow">→</span>
              {{ reconGroupTitle(item.stock_symbol, item.stock_name) }}
            </span>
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
              :loading="applyingKey === item.pair_key"
              :disabled="busy"
              @click="confirmApply(item)"
            >
              是转股，按账面成本结转
            </el-button>
            <el-button
              size="small"
              text
              :disabled="busy"
              @click="markNotConversion(item)"
            >
              不是转股，别再提示
            </el-button>
          </div>
        </li>
      </ul>

      <p v-else class="bond-conv__hint">
        当前没有需要确认的转股。系统每次打开都会重新扫描，新导入的转股会自动出现在这里。
      </p>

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
            <span>
              {{ reconGroupTitle(row.bond_symbol, row.bond_name) }}
              <span class="bond-conv__arrow">→</span>
              {{ reconGroupTitle(row.stock_symbol, row.stock_name) }}
              <span v-if="row.day" class="bond-conv__ignored-day">
                {{ row.day }}
              </span>
            </span>
            <el-button
              size="small"
              text
              :disabled="busy"
              @click="undoIgnore(row)"
            >
              撤销
            </el-button>
          </li>
        </ul>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted } from "vue";
import { reconGroupTitle } from "../utils/reconDisplay";
import {
  formatCents,
  formatShares,
  useBondConversion
} from "../composables/useBondConversion";

defineOptions({ name: "BondConversionPanel" });

/** 写操作成功后通知页面重拉（金额与已实现都变了，别的域也要刷新）。 */
const emit = defineEmits<{ (e: "refresh"): void }>();

const {
  open,
  ignoredOpen,
  loading,
  loadError,
  candidates,
  ignored,
  applyingKey,
  busy,
  load,
  toggle,
  confirmApply,
  markNotConversion,
  undoIgnore
} = useBondConversion(() => emit("refresh"));

onMounted(() => {
  void load();
});
</script>

<style scoped>
.bond-conv {
  padding: var(--space-3) var(--space-standard);
  margin-bottom: var(--space-standard);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-left: 3px solid var(--color-warning);
  border-radius: var(--radius-card);
}

.bond-conv__toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 0;
  font-size: var(--text-body);
  color: var(--text-primary);
  cursor: pointer;
  background: none;
  border: 0;
}

.bond-conv__toggle-action {
  font-size: var(--text-small);
  color: var(--color-primary);
}

.bond-conv__desc,
.bond-conv__note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
}

.bond-conv__hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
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
  padding: var(--space-2) var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
}

.bond-conv__row-title {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.bond-conv__pair {
  font-weight: 600;
  color: var(--text-primary);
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
  font-size: var(--text-small);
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
  gap: var(--space-2);
  margin-top: var(--space-2);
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
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.bond-conv__ignored-day {
  margin-left: var(--space-2);
  color: var(--text-tertiary);
}
</style>
