<!--
  提醒中心 · /asset/alert-center（源 CNB #1684）

  用户原话：「配置价格提醒消息的入口我没有看到啊，没有配置中心吗？」「需要可以统一管理和配置。
  UI 做精致一点。」——这里就是「一页看全 + 批量改」的入口，补的是此前「家庭默认藏在某只
  标的抽屉里」的那半。

  三块：① 家庭默认（沿用默认的标的都用它）② 全部自选（每条规则带「距现价多远」）
  ③ 消息设置入口（弹窗开关 / 静音类别，在 /settings/notifications）。
  不新增顶级菜单（`routeRankGuard.spec.ts` 钉死侧边栏结构）：hidden 路由，入口在自选页图标区。
-->
<script setup lang="ts">
import { computed, onActivated, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import type { WatchlistAlertOverviewRow } from "@/api/watchlistAlerts";
import { useAlertCenter } from "./composables/useAlertCenter";
import AlertItemCard from "./components/AlertItemCard.vue";
import type { AlertRuleDraft } from "./alertCenterModel";

defineOptions({ name: "AlertCenter" });

const route = useRoute();
const router = useRouter();

const {
  rows,
  family,
  loading,
  saving,
  failed,
  onlyConfigured,
  expanded,
  configuredCount,
  visibleRows,
  load,
  saveFamilyDefaults,
  saveItemRule,
  setRuleActive
} = useAlertCenter();

/** 默认下的说明：让用户知道「这条线是我设的、还是系统默认」 */
const familyHint = computed(
  () =>
    `共 ${rows.value.length} 只自选，其中 ${configuredCount.value} 只已单独设过提醒；` +
    "没有单独设过的标的沿用这里的默认口径。"
);

const filterOptions = computed(() => [
  { label: "全部自选", value: "all" as const, count: rows.value.length },
  {
    label: "已设提醒",
    value: "configured" as const,
    count: configuredCount.value
  }
]);

const filterMode = computed({
  get: () =>
    onlyConfigured.value ? ("configured" as const) : ("all" as const),
  set: value => {
    onlyConfigured.value = value === "configured";
  }
});

function isExpanded(id: number): boolean {
  return expanded.value.includes(id);
}

function toggleExpand(id: number): void {
  expanded.value = expanded.value.includes(id)
    ? expanded.value.filter(x => x !== id)
    : [...expanded.value, id];
}

/**
 * 保存单只标的的四类规则：逐条 upsert。
 * 到价两项要把「用户设了价但启用了」与「关掉了」区分开——关掉时也要落库，
 * 否则「家庭默认开着、我关掉」会被默认重新点亮（与抽屉区块同一口径）。
 */
async function onSaveRow(
  row: WatchlistAlertOverviewRow,
  drafts: AlertRuleDraft[]
): Promise<void> {
  for (const draft of drafts) {
    if (draft.isActive && !(Number(draft.threshold) > 0)) {
      ElMessage.warning("请填写有效的阈值");
      return;
    }
    const threshold = Number(draft.threshold ?? 0);
    if (!(threshold > 0)) continue;
    const existing = row.rules.find(r => r.alert_type === draft.alertType);
    // 关掉已存在的规则 → 走 PATCH（不清「已触发过」）；其余一律 upsert。
    // 幅度类「默认开着、这里关掉」也必须落一行停用规则，否则会被默认重新点亮。
    const ok =
      existing && !draft.isActive
        ? await setRuleActive(existing.id, false)
        : await saveItemRule(
            row.item.id,
            draft.alertType,
            threshold,
            draft.isActive
          );
    if (!ok) {
      ElMessage.error("保存失败，请稍后重试");
      return;
    }
  }
  ElMessage.success("提醒已保存");
  await load();
}

async function onSaveFamily(): Promise<void> {
  const ok = await saveFamilyDefaults();
  ElMessage[ok ? "success" : "error"](
    ok ? "默认设置已保存" : "保存失败，请稍后重试"
  );
}

const registerTag = () => {
  useMultiTagsStoreHook().handleTags("push", {
    path: route.path,
    name: route.name as string,
    meta: {
      title: route.meta.title || "提醒中心",
      ...(route.meta as Record<string, unknown>)
    }
  });
};

onMounted(() => {
  registerTag();
  void load();
});
onActivated(registerTag);
</script>

<template>
  <div class="ac-page">
    <PageHeaderBar
      title="提醒中心"
      subtitle="一处设好阈值，到价 / 单日跌幅 / 回撤越线时进消息盒提醒你"
    />

    <div class="ac-shell">
      <section class="ac-card">
        <SectionHeader
          title="默认设置"
          info="这里设的是「没有单独设提醒的标的」用的口径；单只标的可在下方各自覆盖。"
        />
        <div class="ac-family">
          <div class="ac-family__row">
            <span class="ac-family__label">单日跌幅</span>
            <el-switch v-model="family.CHANGE_PCT.is_enabled" size="small" />
            <el-input-number
              v-model="family.CHANGE_PCT.threshold_value"
              size="small"
              class="ac-family__num"
              :controls="false"
              :precision="2"
              :min="0.5"
              :max="50"
              :disabled="!family.CHANGE_PCT.is_enabled"
            />
            <span class="ac-family__unit">% 以上</span>
          </div>
          <div class="ac-family__row">
            <span class="ac-family__label">自高点回撤</span>
            <el-switch v-model="family.DRAWDOWN.is_enabled" size="small" />
            <el-input-number
              v-model="family.DRAWDOWN.threshold_value"
              size="small"
              class="ac-family__num"
              :controls="false"
              :precision="2"
              :min="1"
              :max="90"
              :disabled="!family.DRAWDOWN.is_enabled"
            />
            <span class="ac-family__unit">% 以上</span>
            <span class="ac-family__label">回看</span>
            <el-input-number
              v-model="family.DRAWDOWN.window_days"
              size="small"
              class="ac-family__num"
              :controls="false"
              :precision="0"
              :min="5"
              :max="250"
            />
            <span class="ac-family__unit">个交易日</span>
          </div>
          <div class="ac-family__actions">
            <el-button
              size="small"
              type="primary"
              :loading="saving"
              @click="onSaveFamily"
            >
              保存默认设置
            </el-button>
            <el-button
              size="small"
              text
              @click="router.push('/settings/notifications')"
            >
              消息设置（弹窗开关 / 静音类别）
            </el-button>
          </div>
          <p class="ac-hint">{{ familyHint }}</p>
        </div>
      </section>

      <section class="ac-card">
        <SectionHeader title="我的标的">
          <template #action>
            <SegmentedControl
              v-model="filterMode"
              :options="filterOptions"
              size="small"
              aria-label="筛选已设提醒的标的"
            />
          </template>
        </SectionHeader>

        <PageSkeleton
          v-if="loading && !rows.length"
          :cards="3"
          :table-rows="4"
        />

        <div v-else-if="failed" class="ac-state">
          <p class="ac-hint">提醒数据暂时取不到，请稍后重试。</p>
          <el-button size="small" @click="load">重试</el-button>
        </div>

        <div v-else class="ac-list">
          <AlertItemCard
            v-for="row in visibleRows"
            :key="row.item.id"
            :row="row"
            :expanded="isExpanded(row.item.id)"
            :saving="saving"
            @toggle-expand="toggleExpand(row.item.id)"
            @save="onSaveRow(row, $event)"
          />
          <p v-if="!visibleRows.length" class="ac-hint">
            这里还没有可设置的标的。
          </p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped lang="scss">
.ac-page {
  min-height: 100%;
  padding: var(--space-5);
  background-color: var(--bg-page);
}

.ac-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-standard);
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: var(--space-4) auto 0;
}

.ac-card {
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-raised);
}

.ac-family {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.ac-family__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.ac-family__label {
  font-size: var(--text-label);
  color: var(--text-primary);
}

.ac-family__num {
  width: 96px;
}

.ac-family__unit {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.ac-family__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
}

.ac-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.ac-state {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: flex-start;
}

.ac-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}
</style>
