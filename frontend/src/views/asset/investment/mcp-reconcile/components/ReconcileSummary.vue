<!--
  对账结论 + 账户级概览（#3328）。

  文案纪律（沿用 #3322 的教训）：这里**不写账本**（后端 `wrote=false`），所以
  不能出现「校验通过」「完成导入」这类让人以为数据已落库的说法。而且「高置信」
  只代表账户选对了，不代表全部一致——真实样本 30 笔里有 16 笔有差异仍判 high，
  所以标题必须把「一致 N / 有差异 K」两个数摆出来。
-->
<template>
  <section class="recon-sum">
    <el-alert
      :type="alert.type"
      :title="alert.title"
      :closable="false"
      show-icon
    />

    <ul v-if="result.reasons.length" class="recon-sum__reasons">
      <li v-for="reason in result.reasons" :key="reason">{{ reason }}</li>
    </ul>

    <p class="recon-sum__readonly">
      本次只做比对，<strong>没有写入账本</strong>
      <template v-if="result.ledger.name">
        （对的是「{{ result.ledger.name }}」）
      </template>
    </p>

    <dl class="recon-sum__grid">
      <div v-for="item in metrics" :key="item.label">
        <dt>{{ item.label }}</dt>
        <dd :class="{ 'is-warn': item.warn }">{{ item.value }}</dd>
      </div>
    </dl>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpReconcileResult } from "@/api/mcp";

defineOptions({ name: "McpReconcileSummary" });

const props = defineProps<{ result: McpReconcileResult }>();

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
      const matched = props.result.counts.match;
      const total = props.result.counts.upstream;
      const pending = Math.max(total - matched, 0);
      return {
        type: "success",
        title: `对账完成：上游 ${total} 笔，${matched} 笔一致、${pending} 笔有差异`
      };
    }
    return {
      type: "warning",
      title: "差异较大：可能绑错了账本，请核对下方差异与账户绑定"
    };
  }
);

function money(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `¥${value.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })}`;
}

/** 差额只用正负号表达方向，不套涨跌红绿——这不是行情 */
function signedMoney(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${money(value)}`;
}

const metrics = computed(() => {
  const list = [
    {
      label: "上游持仓市值",
      value: money(upstream.value.totalMarketValue),
      warn: false
    },
    {
      label: "本地持仓市值",
      value: money(local.value.marketValue),
      warn: false
    },
    {
      label: "市值差额",
      value: signedMoney(diff.value.marketValue),
      warn:
        typeof diff.value.marketValue === "number" &&
        Math.abs(diff.value.marketValue) > 0.01
    },
    {
      label: "上游可用资金",
      value: money(upstream.value.availableFunds),
      warn: false
    },
    {
      label: "本地持仓数",
      value: `${local.value.positionCount} 笔`,
      warn: false
    }
  ];
  if (local.value.dormantCount) {
    list.push({
      label: "本地已清仓行",
      value: `${local.value.dormantCount} 笔`,
      warn: false
    });
  }
  return list;
});
</script>

<style scoped>
.recon-sum__reasons {
  padding-left: var(--space-4);
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.recon-sum__readonly {
  margin: var(--space-2) 0 var(--space-3);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.recon-sum__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-3);
  padding: var(--space-3);
  margin: 0;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.recon-sum__grid dt {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-sum__grid dd {
  margin: var(--space-1) 0 0;
  font-size: var(--text-body);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.recon-sum__grid dd.is-warn {
  color: var(--color-warning-ink);
}
</style>
