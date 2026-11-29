<!--
  对账差异分组（#3322）：一类状态一个分组，组内逐条列出「上游 vs 本地」。

  为什么不用 el-table：弹窗只有 600px，而这张表要放 6 列（代码/名称/上游数量/
  成本/本地数量/成本），el-table 实测最小可读宽度 856px 起，横滚体验比两行文本差。
  这里用「一行标题 + 一行数值」的两段式，窄屏也不挤。

  纯展示：不判断差异该不该处理，也不提供任何写入动作——对账只读。
-->
<template>
  <section class="recon-group">
    <h4 class="recon-group__title">
      <span class="recon-group__label">{{ title }}</span>
      <span class="recon-group__count">{{ rows.length }}</span>
    </h4>
    <p v-if="hint" class="recon-group__hint">{{ hint }}</p>
    <ul class="recon-list">
      <li v-for="row in rows" :key="row.code" class="recon-row">
        <div class="recon-row__head">
          <span class="recon-row__name">{{ row.name || "—" }}</span>
          <span class="recon-row__code">{{ row.code }}</span>
          <span class="recon-row__delta" :class="toneClass">{{
            deltaText(row)
          }}</span>
        </div>
        <div class="recon-row__sides">
          <span class="recon-row__side">
            <span class="recon-row__tag">上游</span>
            {{ sideText(row.upstream?.quantity, row.upstream?.costPrice) }}
          </span>
          <span class="recon-row__side">
            <span class="recon-row__tag">本地</span>
            {{ sideText(row.local?.quantity, row.local?.avgPrice) }}
          </span>
        </div>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpReconcileRow, McpReconcileStatus } from "@/api/mcp";

defineOptions({ name: "McpReconcileRowList" });

const props = defineProps<{
  status: McpReconcileStatus;
  title: string;
  /** 一句话说明这类差异意味着什么（别让用户自己猜） */
  hint?: string;
  rows: McpReconcileRow[];
}>();

/** 只有「一边有」和数量差用警告色；成本差多为口径差异，语气放轻 */
const toneClass = computed(() =>
  props.status === "cost_diff" || props.status === "match"
    ? "is-muted"
    : "is-warn"
);

function sideText(
  quantity: number | null | undefined,
  cost: number | null | undefined
): string {
  const qty =
    typeof quantity === "number"
      ? `${quantity.toLocaleString("zh-CN", { maximumFractionDigits: 2 })} 份`
      : "—";
  const price =
    typeof cost === "number"
      ? `@ ¥${cost.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`
      : "";
  return price ? `${qty} ${price}` : qty;
}

function deltaText(row: McpReconcileRow): string {
  if (row.status === "only_upstream") return "上游有、本地没有";
  if (row.status === "only_local") return "本地有、上游没有";
  if (row.status === "match") return "一致";
  if (row.status === "quantity_diff") {
    const diff = row.diff.quantity;
    if (typeof diff !== "number") return "数量不一致";
    const sign = diff > 0 ? "+" : "";
    return `差 ${sign}${diff.toLocaleString("zh-CN", { maximumFractionDigits: 2 })} 份`;
  }
  const pct = row.diff.costPct;
  if (typeof pct !== "number") return "成本不一致";
  return `成本差 ${(pct * 100).toFixed(1)}%`;
}
</script>

<style scoped>
.recon-group + .recon-group {
  margin-top: var(--space-4);
}

.recon-group__title {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin: 0 0 var(--space-1);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

.recon-group__count {
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.recon-group__hint {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-list {
  padding: 0;
  margin: 0;
  list-style: none;
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.recon-row {
  padding: var(--space-2) var(--space-3);
}

.recon-row + .recon-row {
  border-top: 1px solid var(--border-subtle);
}

.recon-row__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
}

.recon-row__name {
  font-size: var(--text-label);
  font-weight: 500;
  color: var(--text-primary);
}

.recon-row__code {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.recon-row__delta {
  margin-left: auto;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}

.recon-row__delta.is-warn {
  color: var(--color-warning-ink);
}

.recon-row__delta.is-muted {
  color: var(--text-tertiary-ink);
}

.recon-row__sides {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: 2px;
}

.recon-row__side {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.recon-row__tag {
  margin-right: var(--space-1);
  color: var(--text-tertiary-ink);
}
</style>
