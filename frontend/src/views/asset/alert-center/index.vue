<!--
  提醒规则 · /asset/alert-center（源 CNB #1684；2026-12-19 并入消息中心统一 shell §13）

  用户原话：「配置价格提醒消息的入口我没有看到啊，没有配置中心吗？」「需要可以统一管理和配置。
  UI 做精致一点。」——这里就是「一页看全 + 批量改」的入口，补的是此前「家庭默认藏在某只
  标的抽屉里」的那半。

  三块：① 家庭默认（沿用默认的标的都用它）② **已设提醒**的标的（列表默认只看它们，
  每条规则带「距现价多远」）③ 通知设置入口（弹窗开关 / 静音类别，在 /settings/notifications）。
  右上角「添加预警」：可从**自选与持仓**里挑、也可搜全市场（源 CNB #1684 二轮）；
  源 CNB #1877 起**池外标的也能直接设提醒**（提醒与自选解耦：规则按业务键建，
  读 / 扫描路径已并上「仅规则」的业务键），页面不再写「请先加入自选」。
  不新增顶级菜单（`routeRankGuard.spec.ts` 钉死侧边栏结构）：hidden 路由，入口在自选页
  与统一消息中心页签。
-->
<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import NotificationHubShell from "@/components/NotificationHubShell/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import { useUnsavedChangesGuard } from "@/composables/useUnsavedChangesGuard";
import type { WatchlistAlertOverviewRow } from "@/api/watchlistAlerts";
import { useAlertCenter } from "./composables/useAlertCenter";
import AlertFamilyCard from "./components/AlertFamilyCard.vue";
import AlertQuotaBar from "./components/AlertQuotaBar.vue";
import AlertItemCard from "./components/AlertItemCard.vue";
import AddAlertDialog from "./components/AddAlertDialog.vue";
import PresetApplyDialog from "./components/PresetApplyDialog.vue";
import AlertHistoryCard from "./components/AlertHistoryCard.vue";
import { type AddAlertTarget } from "./composables/useAlertTargetPicker";
import {
  quotaBlocksAdd,
  quotaView,
  supportsAlert,
  type AlertPresetCategory,
  type AlertPresetRule,
  type AlertRuleDraft
} from "./alertCenterModel";

defineOptions({ name: "AlertCenter" });

const route = useRoute();
const router = useRouter();

const {
  rows,
  family,
  loading,
  saving,
  failed,
  listFilter,
  expanded,
  quota,
  history,
  historyLoading,
  historyFailed,
  configuredCount,
  familyDirty,
  visibleRows,
  alertlessRows,
  load,
  loadHistory,
  saveFamilyDefaults,
  saveRule,
  setRuleActive,
  removeRule,
  applyPreset,
  expandTargets
} = useAlertCenter();

/* 默认设置卡的计数：「口径说明放问号，不进页面正文」——正文只留一个数字。 */
const familyCountText = computed(() => `已单独设 ${configuredCount.value} 只`);

/**
 * 默认设置改过没保存 → 切换页签 / 离开页面前问一句（owner 2026-12-22 点名）。
 *
 * 守卫自带 `onBeforeRouteLeave`：切页签（`router.push`）与任何离开本页的导航都会命中，
 * 无需在本页再接线。`familyDirty` 是快照比对（载入 / 保存后归零），没改过不会打扰。
 */
useUnsavedChangesGuard(() => familyDirty.value, {
  message: "默认设置改了但还没保存，离开后这些修改会丢掉。确定离开吗？",
  confirmButtonText: "放弃修改并离开",
  cancelButtonText: "留在这里"
});

/** 列表筛选（默认「已设提醒」，用户 2026-12-19 明确要求） */
const filterOptions = computed(() => [
  {
    label: "已设提醒",
    value: "configured" as const,
    count: configuredCount.value
  },
  { label: "全部标的", value: "all" as const, count: rows.value.length }
]);

const filterMode = computed({
  get: () => listFilter.value,
  set: value => {
    listFilter.value = value;
  }
});

const addDialogVisible = ref(false);
const presetDialogVisible = ref(false);

/**
 * 「添加预警」入口（源 CNB #1684 三轮）：满额时**不静默置灰**——ui-ux 检索明确
 * 「别用 disabled 隐藏缺什么」。按钮保持可点，点了给出原因（与常驻的额度条同文案），
 * 这样「为什么加不了」是看得见的一句话，而不是一颗点不动的灰按钮。
 */
function openAddDialog(): void {
  if (quotaBlocksAdd(quota.value)) {
    ElMessage.warning(quotaView(quota.value).hint || "免费版提醒条数已达上限");
    return;
  }
  addDialogVisible.value = true;
}

/**
 * 「添加预警」确认（源 CNB #1684 三轮：多选 + 全选 + 批量；#3854：不再「先建自选」；
 * 源 CNB #1877：**池外标的也能直接设**，不再拦「请先加入自选」）。
 *
 * 提醒与自选是两件事：规则按业务键建，读 / 扫描路径（`collect_targets`）已并上「仅规则」
 * 的业务键 ⇒ 全市场里的标的**不必先加自选**就能设提醒（配了就会响）。
 * 无行情品类（经理 / 投顾组合 / 指数）不支持 —— 那种后端会 422，前端直接跳过并说一句。
 */
async function onAddTargets(targets: AddAlertTarget[]): Promise<void> {
  if (!targets.length) return;
  const supported = targets.filter(t => supportsAlert(t.asset_type));
  const unsupported = targets.length - supported.length;
  if (!supported.length) {
    ElMessage.warning(
      "所选标的（经理 / 投顾组合 / 指数）没有可比行情，不支持提醒"
    );
    return;
  }
  expandTargets(supported);
  if (unsupported > 0) {
    ElMessage.info(`${unsupported} 只没有可比行情，已跳过`);
  }
}

function isExpanded(key: string): boolean {
  return expanded.value.includes(key);
}

function toggleExpand(key: string): void {
  expanded.value = expanded.value.includes(key)
    ? expanded.value.filter(x => x !== key)
    : [...expanded.value, key];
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
        : await saveRule(
            row.item,
            draft.alertType,
            threshold,
            draft.isActive,
            draft.stepPct ?? null
          );
    if (!ok) {
      ElMessage.error("保存失败，请稍后重试");
      return;
    }
  }
  ElMessage.success("提醒已保存");
  await load();
}

async function onApplyPreset(payload: {
  category: AlertPresetCategory;
  keys: string[];
  rules: AlertPresetRule[];
}): Promise<void> {
  await applyPreset(payload.keys, payload.rules, payload.category);
  presetDialogVisible.value = false;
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
      title: route.meta.title || "提醒规则",
      ...(route.meta as Record<string, unknown>)
    }
  });
};

onMounted(() => {
  registerTag();
  void load();
  void loadHistory();
});
onActivated(registerTag);
</script>

<template>
  <div class="ac-page">
    <NotificationHubShell
      subtitle="一处设好阈值，到价 / 单日涨跌 / 回撤 / 持有收益率越线时进消息盒提醒你"
    >
      <template #action>
        <el-button type="primary" size="large" @click="openAddDialog">
          <IconifyIconOffline icon="ep:plus" class="mr-1" />
          添加预警
        </el-button>
      </template>

      <div class="ac-shell">
        <AlertFamilyCard
          v-model:family="family"
          :saving="saving"
          :dirty="familyDirty"
          :count-text="familyCountText"
          @save="onSaveFamily"
        />

        <section class="ac-card">
          <SectionHeader title="我的标的">
            <template #action>
              <div class="ac-head-actions">
                <SegmentedControl
                  v-model="filterMode"
                  :options="filterOptions"
                  aria-label="筛选已设提醒的标的"
                />
                <el-button @click="presetDialogVisible = true">
                  套用模板
                </el-button>
              </div>
            </template>
          </SectionHeader>

          <AlertQuotaBar class="ac-quota" :quota="quota" />

          <PageSkeleton
            v-if="loading && !rows.length"
            :cards="3"
            :table-rows="4"
          />

          <div v-else-if="failed" class="ac-state">
            <p class="ac-hint">提醒数据暂时取不到，请稍后重试。</p>
            <el-button @click="load">重试</el-button>
          </div>

          <div v-else class="ac-list">
            <AlertItemCard
              v-for="row in visibleRows"
              :key="row.item.key"
              :row="row"
              :expanded="isExpanded(row.item.key)"
              :saving="saving"
              @toggle-expand="toggleExpand(row.item.key)"
              @save="onSaveRow(row, $event)"
              @delete-rule="removeRule"
            />
            <div v-if="!visibleRows.length" class="ac-empty">
              <p class="ac-hint">
                {{
                  filterMode === "configured"
                    ? "还没有设过提醒的标的。点「添加预警」设第一条。"
                    : "这里还没有可设置的标的。"
                }}
              </p>
              <el-button size="large" @click="openAddDialog">
                <IconifyIconOffline icon="ep:plus" class="mr-1" />
                添加预警
              </el-button>
            </div>
          </div>
        </section>

        <AlertHistoryCard
          :items="history"
          :loading="historyLoading"
          :failed="historyFailed"
          @refresh="loadHistory()"
        />
      </div>
    </NotificationHubShell>

    <AddAlertDialog
      v-model="addDialogVisible"
      :candidates="alertlessRows"
      :quota="quota"
      :saving="saving"
      @confirm="onAddTargets"
    />

    <PresetApplyDialog
      v-model="presetDialogVisible"
      :rows="rows"
      :quota="quota"
      :saving="saving"
      @confirm="onApplyPreset"
    />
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

.ac-quota {
  margin-bottom: var(--space-3);
}

.ac-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.ac-head-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.ac-empty {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: flex-start;
  padding: var(--space-standard) 0;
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
