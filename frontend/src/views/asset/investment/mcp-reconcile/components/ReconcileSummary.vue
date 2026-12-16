<!--
  对账结论区（#3328，UX 重做后二次收敛）。
  文案纪律（沿用 #3322 的教训）：这里**不写账本**（后端 `wrote=false`），所以
  不能出现「校验通过」「完成导入」这类让人以为数据已落库的说法。而且「高置信」
  只代表账户选对了，不代表全部一致——真实样本 30 笔里有 16 笔有差异仍判 high，
  所以标题必须把「一致 N / 有差异 K」两个数摆出来。

  2026-12-16 收敛：账户级五个数字曾是并排卡片墙，是「一坨」的主要来源。
  它们不回答「哪几笔要先管」，收成结论下方一行小字；只读声明也降级为脚注。
-->
<template>
  <section class="recon-sum">
    <SoftBanner :variant="alert.variant" :icon="alert.icon">
      <span class="recon-sum__headline">
        <strong class="recon-sum__pending">{{ pendingCount }}</strong>
        笔待核对
        <span class="recon-sum__matched"
          >· {{ matchedCount }} 笔一致，无需处理</span
        >
      </span>
      <span v-if="alert.message" class="recon-sum__context">{{
        alert.message
      }}</span>
    </SoftBanner>

    <ul v-if="result.reasons.length" class="recon-sum__reasons">
      <li v-for="reason in result.reasons" :key="reason">{{ reason }}</li>
    </ul>

    <p v-if="metaText" class="recon-sum__meta">{{ metaText }}</p>
    <p class="recon-sum__readonly">
      本次只做比对，未写入账本<template v-if="result.ledger.name">
        · 对的是「{{ result.ledger.name }}」</template
      >
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpReconcileResult } from "@/api/mcp";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { countPendingRows } from "../reconcileGroups";

defineOptions({ name: "McpReconcileSummary" });

const props = defineProps<{ result: McpReconcileResult }>();

const upstream = computed(() => props.result.account_summary.upstream);
const local = computed(() => props.result.account_summary.local);
const diff = computed(() => props.result.account_summary.diff);

/** 待核对 = 非 match 的行；与「上游 N 笔 − 一致 M 笔」口径一致（#3322 两个数都要给） */
const pendingCount = computed(() => countPendingRows(props.result.rows));
const matchedCount = computed(() => props.result.counts.match);

const alert = computed<{
  variant: "success" | "warning" | "info";
  icon: string;
  message: string;
}>(() => {
  if (props.result.ledger_state === "empty") {
    return {
      variant: "info",
      icon: "ep:info-filled",
      message: "这个账本还没有持仓：本次结果可作为期初建仓的参照"
    };
  }
  if (props.result.confidence === "high") {
    return {
      variant: pendingCount.value ? "warning" : "success",
      icon: pendingCount.value ? "ep:warning-filled" : "ep:circle-check-filled",
      message: ""
    };
  }
  return {
    variant: "warning",
    icon: "ep:warning-filled",
    message: "差异较大：可能绑错了账本，请核对下方差异与账户绑定"
  };
});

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

/**
 * 账户级概览压成一行小字，不占黄金位。两侧都没给市值时不显示（期初空账本）。
 * 差额只在超过 1 分时补，避免「差 ¥0.00」这种噪音。
 */
const metaText = computed(() => {
  const upMarket = upstream.value.totalMarketValue;
  const localMarket = local.value.marketValue;
  if (typeof upMarket !== "number" && typeof localMarket !== "number") {
    return "";
  }
  const parts = [
    `上游持仓市值 ${money(upMarket)}`,
    `本地 ${money(localMarket)}`
  ];
  const gap = diff.value.marketValue;
  if (typeof gap === "number" && Math.abs(gap) > 0.01) {
    parts.push(`差 ${signedMoney(gap)}`);
  }
  return parts.join(" · ");
});
</script>

<style scoped>
.recon-sum__headline {
  display: block;
  font-size: var(--text-body);
  line-height: 1.6;
}

.recon-sum__pending {
  font-size: var(--text-num-strong);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.recon-sum__matched {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.recon-sum__context {
  display: block;
  margin-top: var(--space-1);
  font-size: var(--text-label);
  line-height: 1.6;
}

.recon-sum__reasons {
  padding-left: var(--space-4);
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.recon-sum__meta {
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.recon-sum__readonly {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
