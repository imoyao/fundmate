<!--
  提醒中心的一行（源 CNB #1684）：标的身份 + 生效规则摘要 + 距现价多远 + 就地编辑。
  交互只用 el-button（不给 div 挂 @click）——可访问性守卫要求可点元素有键盘路径。
-->
<script setup lang="ts">
import { computed } from "vue";
import { ElMessage } from "element-plus";
import { formatPrice } from "@/utils/pricePrecision";
import type { WatchlistAlertOverviewRow } from "@/api/watchlistAlerts";
import AlertRuleEditor from "./AlertRuleEditor.vue";
import {
  distanceOf,
  ruleChipText,
  summarizeRules,
  type AlertRuleDraft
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
}>();

const assetType = computed(() =>
  (props.row.item.asset_type ?? "").toLowerCase()
);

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
        assetType.value
      )?.text ?? ""
  }))
);

const quoteLine = computed(() => {
  if (!props.row.has_quote) return "该品类没有行情数据";
  const q = props.row.quote;
  if (q.latest == null) return "暂无行情";
  const asOf = q.as_of ? ` · 截至 ${q.as_of}` : "";
  return `现价 ${formatPrice(q.latest, assetType.value)}${asOf}`;
});

function onSave(payload: AlertRuleDraft[]) {
  if (!payload.length) {
    ElMessage.warning("没有可保存的规则");
    return;
  }
  emit("save", payload);
}
</script>

<template>
  <article class="aic-card">
    <header class="aic-head">
      <div class="aic-head__main">
        <h3 class="aic-head__name">{{ row.item.name }}</h3>
        <span class="aic-head__symbol">{{ row.item.symbol }}</span>
      </div>
      <div class="aic-head__meta">
        <span class="aic-head__quote">{{ quoteLine }}</span>
        <el-button
          size="small"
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
      </li>
    </ul>
    <p v-else class="aic-empty">
      还没有提醒规则。{{ row.has_quote ? "点「设置」设一条到价线。" : "" }}
    </p>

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

.aic-head__name {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.aic-head__symbol {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.aic-head__meta {
  display: flex;
  gap: var(--space-3);
  align-items: center;
}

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

.aic-rule {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
}

.aic-rule__chip {
  padding: 2px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-primary);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-pill);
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
