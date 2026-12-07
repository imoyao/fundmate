<!--
  LedgerSyncStrip · 「数据同步」对照条（2026-12-07，原 LedgerSyncCard 的重构）

  ## 为什么从一整张卡收成一条

  原来同步是独立区块：SectionHeader + CardBlock，三指标 + 能力清单 + 两段说明，
  占一屏；而它挂载的位置在 `LedgerDetailOverview` **之后**，也就是「账本概览 →
  类现金 → 收益日历 → 收益归因 → 持仓结构 → 持仓穿透」之后才轮到它。
  想看「上游说多少 / 我本地算多少」得滚 4~5 屏——对比这件事在那个位置根本发生不了。

  对比要同屏才成立，故本组件**挂在概览卡内部**（`LedgerDetailOverview` 的
  CardBlock 末尾，与指标格同属一张卡、一条分隔线之隔）：上游与本地两个数并排，
  差额就在旁边。

  ## 收起来的是什么、没丢什么

  能力清单、留痕说明、六项上游数字全部保留，收进「详情」展开区（`LedgerSyncDetails`）。
  它们是第一次要看、之后很少看的内容，不该每次进页面都占半屏。

  ## 只读契约（D140，未变）

  「立即同步」跑的是对账（后端 `wrote=false`）：只读上游、在同步记录上留一条
  「上游这么说」的声明，不改本账本的流水与持仓。写数据仍走「同步流水」→ 勾选 → 提交。
-->
<template>
  <div v-if="bound" class="sync-strip" data-region="ledger-sync">
    <div class="sync-strip__row">
      <span class="sync-strip__provider">{{ data?.provider_name }}</span>
      <span class="sync-strip__meta">
        {{ accountLabel }}
        <span class="sync-strip__dot" aria-hidden="true">·</span>
        上次同步 {{ lastSyncText }}
      </span>

      <!-- 对照：两个同口径的数并排。差值用后端算好的 `diff_market_value`
           （上游 − 本地，缺任一侧为 null），前端不重算差额，只把小比例换算出来。 -->
      <div
        v-if="statement"
        class="sync-strip__compare"
        data-region="sync-compare"
      >
        <span class="sync-strip__pair">
          <span class="sync-strip__label">上游持仓市值</span>
          <MoneyDisplay
            :value="statement.total_market_value"
            size="sm"
            :show-sign="false"
          />
        </span>
        <span class="sync-strip__arrow" aria-hidden="true">⇄</span>
        <span class="sync-strip__pair">
          <span class="sync-strip__label">本地持仓市值</span>
          <MoneyDisplay
            :value="statement.local_market_value"
            size="sm"
            :show-sign="false"
          />
        </span>
        <span class="sync-strip__diff" :class="{ 'is-low': lowConfidence }">
          <span class="sync-strip__label">差额</span>
          <span class="sync-strip__diff-value">{{ diffText }}</span>
          <span v-if="diffRateText" class="sync-strip__diff-rate">{{
            diffRateText
          }}</span>
        </span>
      </div>
      <p v-else class="sync-strip__empty">
        还没有同步过——点「立即同步」会从上游拉一次账户汇总与持仓，并把上游的说法记进同步记录。
      </p>

      <div class="sync-strip__actions">
        <el-button
          size="small"
          :loading="running"
          :disabled="running"
          data-action="sync-now"
          @click="syncNow"
        >
          立即同步
        </el-button>
        <el-button size="small" plain @click="goReconcile">对账结果</el-button>
        <el-button size="small" text @click="goImport">同步流水</el-button>
        <!-- 原生 button 而非 el-button：它是「展开说明」不是页面动作，
             混在动作组里会被读成第四个提交按钮。 -->
        <button
          type="button"
          class="sync-strip__toggle"
          :aria-expanded="expanded"
          @click="expanded = !expanded"
        >
          {{ expanded ? "收起详情" : "详情" }}
        </button>
      </div>
    </div>

    <p v-if="errorText" class="sync-strip__error">
      {{ errorText }}
      <el-button
        v-if="authFailed"
        size="small"
        link
        type="primary"
        @click="goConnections"
      >
        去重新授权
      </el-button>
    </p>

    <LedgerSyncDetails
      v-if="expanded"
      :metrics="metrics"
      :caps="caps"
      :change-text="changeText"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import LedgerSyncDetails from "./LedgerSyncDetails.vue";
import { useLedgerSync } from "../composables/useLedgerSync";
import { formatAmount } from "../ledgerSyncModel";

defineOptions({ name: "LedgerSyncStrip" });

const props = defineProps<{
  /** 账本 id；非有限数字时整块不渲染（与页面其他区块同一判据） */
  ledgerId: number | null;
}>();

const expanded = ref(false);

const {
  data,
  bound,
  statement,
  metrics,
  caps,
  lastSyncText,
  changeText,
  running,
  errorText,
  authFailed,
  syncNow,
  goReconcile,
  goImport,
  goConnections
} = useLedgerSync(() => props.ledgerId);

const accountLabel = computed(() => {
  const link = data.value?.link;
  if (!link) return "";
  return link.upstream_account_id || link.group || "";
});

/**
 * 差额文案：**带符号**（+ 上游多算 / − 本地多算），缺一侧就 `—`。
 *
 * 与 `buildSyncMetrics` 的 `diff` 格同源同口径，两处不各自格式化——
 * 一个页面里同一个数出现两种写法，用户只会怀疑哪个是真的。
 */
const diffText = computed(() => {
  const value = statement.value?.diff_market_value;
  if (value == null) return "—";
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return `${sign}¥${formatAmount(Math.abs(value))}`;
});

/** 差额比例（相对本地持仓市值）。分母缺失 / 为 0 时不编造比例。 */
const diffRateText = computed(() => {
  const value = statement.value?.diff_market_value;
  const local = statement.value?.local_market_value;
  if (value == null || !local) return "";
  const rate = (value / local) * 100;
  if (!Number.isFinite(rate)) return "";
  const sign = rate > 0 ? "+" : rate < 0 ? "−" : "";
  return `${sign}${Math.abs(rate).toFixed(2)}%`;
});

/**
 * 差异是否「大到该去对账」。
 *
 * 判据取后端声明里的 `confidence`（同一次对账的置信度），**不在前端另设阈值**：
 * 前端自定 1% / 5% 之类会与「立即同步」后的提示文案打架——那条提示用的就是
 * `confidence === "low"`，两处必须同一个标准。
 */
const lowConfidence = computed(() => statement.value?.confidence === "low");
</script>

<style scoped>
/* 与概览卡内的指标格同处一张卡：靠一条上边线分区，不另起卡片 */
.sync-strip {
  padding-top: var(--space-4);
  margin-top: var(--space-5);
  border-top: 1px solid var(--border-light);
}

.sync-strip__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
}

.sync-strip__provider {
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.sync-strip__meta {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-strip__dot {
  margin: 0 2px;
}

.sync-strip__compare {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
}

.sync-strip__pair {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
}

.sync-strip__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-strip__arrow {
  color: var(--text-tertiary-ink);
}

.sync-strip__diff {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
  padding: 2px 8px;
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.sync-strip__diff-value {
  font-size: var(--text-label);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.sync-strip__diff-rate {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

/* 低置信：上游与本地差异大到后端自己都不确信。用警示墨色标出来，
   但**不**用涨跌色（差额不是盈亏）。 */
.sync-strip__diff.is-low {
  background-color: var(--color-warning-20);
}

.sync-strip__diff.is-low .sync-strip__diff-value,
.sync-strip__diff.is-low .sync-strip__diff-rate {
  color: var(--color-warning-ink);
}

.sync-strip__empty {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-strip__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  align-items: center;
  margin-left: auto;
}

.sync-strip__toggle {
  padding: 0 4px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: 0;
}

.sync-strip__toggle:hover {
  color: var(--brand-ink);
}

.sync-strip__error {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--color-warning-ink);
}
</style>
