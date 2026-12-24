<!--
  提醒中心的一行（源 CNB #1684；2026-12-22 源 CNB #1877 起「设置」打开抽屉而非就地展开）

  标的身份 + 生效规则摘要 + 距现价多远。交互只用 el-button / button（不给 div 挂 @click）
  ——可访问性守卫要求可点元素有键盘路径。

  **列表不承载表单**：7 类阈值的表单内联展开会把一张卡撑到 400px+，列表就扫不动了。
  点「设置」→ 页面开 `AlertRuleDrawer`（右侧抽屉，与自选速览抽屉同一套容器语言）。

  2026-12-22 规则管理：
  - 每条自有规则两个动作：启停切换（按 `is_active` 显示「停用」/「启用」）+「删除」。
    此前只有「删除」，幅度类还写成「恢复默认」——想临时关掉一条线只能删掉重建，
    阈值与「已触发过」记录一起丢；
  - 卡片级「全部停用 / 全部启用 / 全部删除」只作用于**本产品自有规则**（`row.rules`），
    不碰家庭默认；全部动作一次批量请求（不是 N 次往返）；
  - 「删除即回到家庭默认」：不再有独立的「恢复」动作——删掉覆盖行自然回到默认，
    删除确认文案会把后果说清。
-->
<script setup lang="ts">
import { computed } from "vue";
import { formatPrice } from "@/utils/pricePrecision";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import {
  distanceOf,
  identityOf,
  inactiveRuleSummary,
  ruleChipText,
  ruleToggleActionText,
  summarizeRules,
  type AlertRuleSummary,
  type InactiveRuleSummary
} from "../alertCenterModel";

defineOptions({ name: "AlertItemCard" });

const props = defineProps<{
  row: WatchlistAlertOverviewRow;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "open-editor"): void;
  /** 启停一批规则（单条与整卡共用；ids 长度不同而已） */
  (e: "toggle-rules", ids: number[], isActive: boolean): void;
  (
    e: "delete-rule",
    payload: {
      ruleId: number;
      alertType: WatchlistAlertType;
      threshold: number;
    }
  ): void;
  (e: "bulk-delete"): void;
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

const activeIds = computed(() =>
  props.row.rules.filter(rule => rule.is_active !== false).map(rule => rule.id)
);
const inactiveIds = computed(() =>
  props.row.rules.filter(rule => rule.is_active === false).map(rule => rule.id)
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

function ruleOf(alertType: WatchlistAlertType) {
  return props.row.rules.find(
    rule => rule.alert_type === alertType && rule.is_active !== false
  );
}

function onToggleActive(rule: AlertRuleSummary): void {
  const target = ruleOf(rule.alertType);
  if (!target) return;
  emit("toggle-rules", [target.id], false);
}

function onEnableInactive(item: InactiveRuleSummary): void {
  emit("toggle-rules", [item.id], true);
}

function onDeleteActive(rule: AlertRuleSummary): void {
  const target = ruleOf(rule.alertType);
  if (!target) return;
  emit("delete-rule", {
    ruleId: target.id,
    alertType: rule.alertType,
    threshold: target.threshold_value
  });
}

function onDeleteInactive(item: InactiveRuleSummary): void {
  const target = props.row.rules.find(rule => rule.id === item.id);
  emit("delete-rule", {
    ruleId: item.id,
    alertType: item.alertType,
    threshold: target?.threshold_value ?? 0
  });
}

/** 卡片级动作：命令值 → 目标 id 集合；「删除」单独出去（要二次确认） */
function onBulkCommand(command: string): void {
  if (command === "delete") {
    emit("bulk-delete");
    return;
  }
  const enable = command === "enable";
  emit("toggle-rules", enable ? inactiveIds.value : activeIds.value, enable);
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
        <el-button plain @click="emit('open-editor')">设置</el-button>
        <!-- 无自有规则的行（只沿用家庭默认 / 完全没设）不显示整卡动作：
             那三个动作都只作用于 `row.rules`，没有规则时点了也是空跑 -->
        <el-dropdown
          v-if="row.rules.length"
          trigger="click"
          :disabled="saving"
          @command="onBulkCommand"
        >
          <el-button plain :disabled="saving" aria-label="批量操作提醒规则">
            更多
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-if="activeIds.length" command="disable">
                全部停用（{{ activeIds.length }}）
              </el-dropdown-item>
              <el-dropdown-item v-if="inactiveIds.length" command="enable">
                全部启用（{{ inactiveIds.length }}）
              </el-dropdown-item>
              <el-dropdown-item command="delete" divided>
                全部删除（{{ row.rules.length }}）
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <ul v-if="rules.length" class="aic-rules">
      <li v-for="rule in rules" :key="rule.alertType" class="aic-rule">
        <span class="aic-rule__chip">{{ rule.chip }}</span>
        <span v-if="rule.distance" class="aic-rule__distance">{{
          rule.distance
        }}</span>
        <span v-if="rule.source === 'item'" class="aic-rule__actions">
          <el-button
            size="small"
            text
            :loading="saving"
            @click="onToggleActive(rule)"
          >
            {{ ruleToggleActionText(true) }}
          </el-button>
          <el-button
            size="small"
            text
            type="danger"
            :disabled="saving"
            @click="onDeleteActive(rule)"
          >
            删除
          </el-button>
        </span>
      </li>
    </ul>
    <ul v-if="inactiveRules.length" class="aic-rules aic-rules--inactive">
      <li v-for="item in inactiveRules" :key="item.id" class="aic-rule">
        <span class="aic-rule__chip is-inactive">{{ item.text }}</span>
        <span class="aic-rule__actions">
          <el-button
            size="small"
            text
            :loading="saving"
            @click="onEnableInactive(item)"
          >
            {{ ruleToggleActionText(false) }}
          </el-button>
          <el-button
            size="small"
            text
            type="danger"
            :disabled="saving"
            @click="onDeleteInactive(item)"
          >
            删除
          </el-button>
        </span>
      </li>
    </ul>
    <!-- 「全部标的」视图里没设过规则的行不再渲染「未设提醒」占位：
         那是一句没有信息量的空态（每行都写一遍就是噪声），而「设置」按钮本身
         已经说明了这行能做什么；沿用家庭默认的行由上方 chip 的「（沿用默认）」表达。 -->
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

.aic-rule__actions {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  margin-left: auto;
}
</style>
