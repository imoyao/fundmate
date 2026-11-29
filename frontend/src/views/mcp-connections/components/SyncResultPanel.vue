<!--
  对账结果面板（#3322，原「同步结果」）：结论 + 账户级对比 + 差异分组。

  语义变了，文案必须跟着变：这里**不写账本**（后端 `wrote=false`），所以不能出现
  「校验通过」「完成导入」这类让人以为数据已落库的说法——旧版正是靠一句
  「校验通过 · 完成」把「假导入」卖给了用户。现在第一行就明说「本次没有写入账本」。

  纯展示 + 动作转发：「仍要导入」已删除（对账没有这条路），只剩换账户重试/关闭。
-->
<template>
  <div>
    <el-alert
      :type="alert.type"
      :title="alert.title"
      :closable="false"
      show-icon
    />

    <ul v-if="result.reasons.length" class="recon-reasons">
      <li v-for="reason in result.reasons" :key="reason">{{ reason }}</li>
    </ul>

    <p class="recon-readonly">
      本次只做比对，<strong>没有写入账本</strong>
      <template v-if="result.ledger.name">
        （对的是「{{ result.ledger.name }}」）
      </template>
    </p>

    <dl class="recon-summary">
      <div>
        <dt>上游持仓市值</dt>
        <dd>{{ money(upstream.totalMarketValue) }}</dd>
      </div>
      <div>
        <dt>本地持仓市值</dt>
        <dd>{{ money(local.marketValue) }}</dd>
      </div>
      <div>
        <dt>市值差额</dt>
        <dd :class="{ 'is-warn': diffTone === 'warn' }">
          {{ signedMoney(diff.marketValue) }}
        </dd>
      </div>
      <div>
        <dt>上游可用资金</dt>
        <dd>{{ money(upstream.availableFunds) }}</dd>
      </div>
      <div>
        <dt>本地持仓数</dt>
        <dd>{{ local.positionCount }} 笔</dd>
      </div>
      <div v-if="local.dormantCount">
        <dt>本地已清仓行</dt>
        <dd>{{ local.dormantCount }} 笔</dd>
      </div>
    </dl>

    <ReconcileRowList
      v-if="onlyUpstream.length"
      status="only_upstream"
      title="只有上游有"
      hint="本地账本里没有这些标的：可能是本地漏记，也可能是账本选错了。"
      :rows="onlyUpstream"
    />
    <ReconcileRowList
      v-if="onlyLocal.length"
      status="only_local"
      title="只有本地有"
      hint="上游账户里没有这些标的：本地可能多记、上游可能已清仓，也可能是口径差（货币基金/现金理财未必出现在上游持仓里）。"
      :rows="onlyLocal"
    />
    <ReconcileRowList
      v-if="quantityDiff.length"
      status="quantity_diff"
      title="数量不一致"
      hint="同一个标的，持仓数量对不上——优先核对本地流水。"
      :rows="quantityDiff"
    />
    <ReconcileRowList
      v-if="costDiff.length"
      status="cost_diff"
      title="成本价不一致"
      hint="数量一致、成本不同：上游成本常含费用或按摊薄计算，未必是你记错了。"
      :rows="costDiff"
    />
    <ReconcileRowList
      v-if="matchRows.length"
      status="match"
      title="一致"
      hint="数量与成本都在容差内，无需处理。"
      :rows="matchRows"
    />
    <el-button
      v-if="hiddenMatch"
      link
      type="primary"
      class="recon-more"
      @click="showAllMatch = !showAllMatch"
    >
      {{ showAllMatch ? "收起一致项" : `还有 ${hiddenMatch} 笔一致，展开` }}
    </el-button>

    <p v-if="!result.rows.length" class="recon-empty">
      两边都没有持仓（上游账户可能是空的，或账户类型选错了）。
    </p>

    <div class="recon-footer">
      <el-button @click="emit('retry')">换账户重试</el-button>
      <el-button type="primary" plain @click="emit('flow')">
        {{ result.ledger_state === "empty" ? "按期初建仓写入" : "同步流水" }}
      </el-button>
      <el-button type="primary" @click="emit('done')">关闭</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { McpReconcileResult } from "@/api/mcp";
import ReconcileRowList from "./ReconcileRowList.vue";

defineOptions({ name: "McpSyncResultPanel" });

const props = defineProps<{ result: McpReconcileResult }>();

const emit = defineEmits<{
  /** 换账户重试 */
  retry: [];
  /** 关闭对话框 */
  done: [];
  /** 去写库：对账只给结论，真要把差异变成账本数据得走流水/期初建仓（#3326） */
  flow: [];
}>();

/** 一致项默认只露 3 条：一个 30 笔的账户全展开会把差异挤出视野 */
const MATCH_PREVIEW = 3;
const showAllMatch = ref(false);

const upstream = computed(() => props.result.account_summary.upstream);
const local = computed(() => props.result.account_summary.local);
const diff = computed(() => props.result.account_summary.diff);

const alert = computed<{ type: "success" | "warning" | "info"; title: string }>(
  () => {
    if (props.result.ledger_state === "empty") {
      return {
        type: "info",
        title: "这个账本还没有持仓：本次结果可作为期初建仓的参照"
      };
    }
    if (props.result.confidence === "high") {
      // 高置信只代表「账户看起来选对了」，不代表「全部一致」。
      // 真实样本：30 笔里 14 笔一致、16 笔有差异，仍判 high（差异率算的是
      // 「一边有另一边没有」）。标题必须把两个数都摆出来，否则用户看到
      // 「对账完成」就以为没问题了。
      const matched = props.result.counts.match;
      const total = props.result.counts.upstream;
      return {
        type: "success",
        title: `对账完成：上游 ${total} 笔，${matched} 笔一致、${Math.max(total - matched, 0)} 笔有差异`
      };
    }
    return {
      type: "warning",
      title: "差异较大：可能绑错了账本，请核对下方差异与账户绑定"
    };
  }
);

/** 差额只用正负号表达方向，不套涨跌红绿——这不是行情 */
const diffTone = computed(() => {
  const value = diff.value.marketValue;
  return typeof value === "number" && Math.abs(value) > 0.01 ? "warn" : "plain";
});

function pick(status: string) {
  return props.result.rows.filter(row => row.status === status);
}

const onlyUpstream = computed(() => pick("only_upstream"));
const onlyLocal = computed(() => pick("only_local"));
const quantityDiff = computed(() => pick("quantity_diff"));
const costDiff = computed(() => pick("cost_diff"));
const matchAll = computed(() => pick("match"));
const matchRows = computed(() =>
  showAllMatch.value ? matchAll.value : matchAll.value.slice(0, MATCH_PREVIEW)
);
const hiddenMatch = computed(
  () => matchAll.value.length - matchRows.value.length
);

function money(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `¥${value.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })}`;
}

function signedMoney(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (Math.abs(value) < 0.01) return "¥0.00";
  const sign = value > 0 ? "+" : "-";
  return `${sign}${money(Math.abs(value))}`;
}
</script>

<style scoped>
.recon-reasons {
  padding-left: var(--space-5);
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.recon-readonly {
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.recon-summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-2) var(--space-3);
  padding: var(--space-3);
  margin: var(--space-3) 0 0;
  font-variant-numeric: tabular-nums;
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.recon-summary dt {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-summary dd {
  margin: 2px 0 0;
  font-size: var(--text-body);
  color: var(--text-primary);
}

.recon-summary dd.is-warn {
  color: var(--color-warning-ink);
}

.recon-more {
  margin-top: var(--space-2);
}

.recon-empty {
  margin: var(--space-4) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-footer {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
  margin-top: var(--space-4);
}
</style>
