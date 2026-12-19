<!--
  提醒中心的一行（源 CNB #1684）：标的身份 + 生效规则摘要 + 距现价多远 + 就地编辑。
  交互只用 el-button（不给 div 挂 @click）——可访问性守卫要求可点元素有键盘路径。
-->
<script setup lang="ts">
import { computed } from "vue";
import { ElMessage } from "element-plus";
import { formatPrice } from "@/utils/pricePrecision";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import AlertRuleEditor from "./AlertRuleEditor.vue";
import {
  distanceOf,
  identityOf,
  inactiveRuleSummary,
  ruleChipText,
  ruleDeleteActionText,
  summarizeRules,
  type AlertRuleDraft,
  type InactiveRuleSummary
} from "../alertCenterModel";

defineOptions({ name: "AlertItemCard" });

const props = defineProps<{
  row: WatchlistAlertOverviewRow;
  expanded: boolean;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "toggle-expand"): void;
  (e: "save", payload: AlertRuleDraft[]): void;
  (e: "delete-rule", payload: { ruleId: number; actionText: string }): void;
}>();

const assetType = computed(() =>
  (props.row.item.asset_type ?? "").toLowerCase()
);

/** 身份展示（ui-ux 第 1 条）：名称不可信就兜底「代码待补名称」，编码只渲染一次 */
const identity = computed(() => identityOf(props.row.item));

const summaries = computed(() =>
  summarizeRules(props.row.rules, props.row.effective)
);

/** 每条生效规则各带一句「距现价多远」（无行情 / 无报价时为空串，不显示） */
const rules = computed(() =>
  summaries.value.map(rule => ({
    ...rule,
    chip: ruleChipText(rule, assetType.value),
    distance:
      distanceOf(
        rule.alertType,
        rule.threshold,
        props.row.quote,
        assetType.value,
        props.row.holding
      )?.text ?? ""
  }))
);

/** 停用 / 已触发规则单独列出：不随生效摘要消失，看得见状态与触发时间 */
const inactiveRules = computed(() =>
  inactiveRuleSummary(props.row.rules, assetType.value)
);

const quoteLine = computed(() => {
  if (!props.row.has_quote) return "该品类没有行情数据";
  const q = props.row.quote;
  if (q.latest == null) return "暂无行情";
  const asOf = q.as_of ? ` · 截至 ${q.as_of}` : "";
  return `现价 ${formatPrice(q.latest, assetType.value)}${asOf}`;
});

/** 持有收益率基准（只有持仓且有收益率时显示） */
const holdingLine = computed(() => {
  const h = props.row.holding;
  if (!h?.has_holding || h.return_pct == null) return "";
  const sign = h.return_pct >= 0 ? "+" : "";
  return `持有 ${sign}${h.return_pct.toFixed(2)}%`;
});

function onSave(payload: AlertRuleDraft[]) {
  if (!payload.length) {
    ElMessage.warning("没有可保存的规则");
    return;
  }
  emit("save", payload);
}

function onDeleteActive(alertType: WatchlistAlertType): void {
  const rule = props.row.rules.find(
    r => r.alert_type === alertType && r.is_active !== false
  );
  if (!rule) return;
  emit("delete-rule", {
    ruleId: rule.id,
    actionText: ruleDeleteActionText(alertType)
  });
}

function onDeleteInactive(item: InactiveRuleSummary): void {
  emit("delete-rule", {
    ruleId: item.id,
    actionText: ruleDeleteActionText(item.alertType)
  });
}
</script>

<template>
  <article class="aic-card">
    <header class="aic-head">
      <div class="aic-head__main">
        <span v-if="identity.badge" class="aic-head__badge">{{
          identity.badge
        }}</span>
        <h3
          class="aic-head__name"
          :class="{ 'is-fallback': identity.fallback }"
        >
          {{ identity.name }}
        </h3>
        <span class="aic-head__symbol">{{ identity.code }}</span>
      </div>
      <div class="aic-head__meta">
        <span v-if="holdingLine" class="aic-head__holding">{{
          holdingLine
        }}</span>
        <span class="aic-head__quote">{{ quoteLine }}</span>
        <el-button
          plain
          :aria-expanded="expanded"
          @click="emit('toggle-expand')"
        >
          {{ expanded ? "收起" : "设置" }}
        </el-button>
      </div>
    </header>

    <ul v-if="rules.length" class="aic-rules">
      <li v-for="rule in rules" :key="rule.alertType" class="aic-rule">
        <span class="aic-rule__chip">{{ rule.chip }}</span>
        <span v-if="rule.distance" class="aic-rule__distance">{{
          rule.distance
        }}</span>
        <el-button
          v-if="rule.source === 'item'"
          size="small"
          plain
          :loading="saving"
          @click="onDeleteActive(rule.alertType)"
        >
          {{ ruleDeleteActionText(rule.alertType) }}
        </el-button>
      </li>
    </ul>
    <ul v-if="inactiveRules.length" class="aic-rules aic-rules--inactive">
      <li v-for="item in inactiveRules" :key="item.id" class="aic-rule">
        <span class="aic-rule__chip is-inactive">{{ item.text }}</span>
        <el-button
          size="small"
          plain
          :loading="saving"
          @click="onDeleteInactive(item)"
        >
          {{ ruleDeleteActionText(item.alertType) }}
        </el-button>
      </li>
    </ul>
    <!-- 未设提醒的行只写 ≤6 字的「未设提醒」；完整教学句只在空态出现一次
         （ui-ux「Empty States」：给帮助 + 动作，不是每行都念一遍——「全部自选」
         视图里 496 行都写长句就是纯噪声）。 -->
    <p v-else-if="!inactiveRules.length" class="aic-empty">未设提醒</p>

    <div v-if="expanded" class="aic-editor">
      <AlertRuleEditor :row="row" :saving="saving" @save="onSave" />
    </div>
  </article>
</template>

<style scoped lang="scss">
.aic-card {
  padding: var(--space-compact);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.aic-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
}

.aic-head__main {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  min-width: 0;
}

.aic-head__badge {
  flex-shrink: 0;
  padding: 0 5px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-xs);
}

.aic-head__name {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.aic-head__name.is-fallback {
  color: var(--text-secondary);
}

.aic-head__symbol {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aic-head__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
}

.aic-head__holding,
.aic-head__quote {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.aic-rules {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: 0;
  margin: var(--space-3) 0 0;
  list-style: none;
}

.aic-rules--inactive {
  margin-top: var(--space-2);
}

.aic-rule {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.aic-rule__chip {
  padding: 2px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-pill);
}

.aic-rule__chip.is-inactive {
  color: var(--text-secondary);
  background-color: transparent;
  border: 1px dashed var(--border-default);
}

.aic-rule__distance {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.aic-empty {
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aic-editor {
  padding-top: var(--space-3);
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
}
</style>
