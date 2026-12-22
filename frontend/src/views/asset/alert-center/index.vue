<!--
  提醒规则 · 消息中心「提醒规则」面板（源 CNB #1684；2026-12-19 统一 shell §13；
  2026-12-22 单路由页签 §14 起**不自带页头**，由 views/notifications/hub.vue 统一渲染）

  主操作「添加预警」用 `<Teleport>` 挂进壳的页头操作槽，且只在激活时占位。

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
import { ElMessage } from "element-plus";
import { HUB_ACTION_SLOT_ID } from "@/components/NotificationHubShell/hubTabs";
import { useHubPanelActive } from "@/components/NotificationHubShell/hubPanel";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import PageSkeleton from "@/components/PageSkeleton/index.vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { useUnsavedChangesGuard } from "@/composables/useUnsavedChangesGuard";
import { useHubPanelGuard } from "@/components/NotificationHubShell/hubLeaveGuard";
import type { WatchlistAlertOverviewRow } from "@/api/watchlistAlerts";
import { useAlertCenter } from "./composables/useAlertCenter";
import AlertFamilyCard from "./components/AlertFamilyCard.vue";
import AlertQuotaBar from "./components/AlertQuotaBar.vue";
import AlertItemCard from "./components/AlertItemCard.vue";
import AddAlertDialog from "./components/AddAlertDialog.vue";
import PresetApplyDialog from "./components/PresetApplyDialog.vue";
import AlertRuleDrawer from "./components/AlertRuleDrawer.vue";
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

/** 只有激活的那一页才往页头操作槽挂按钮（Teleport 内容不继承外层 `v-show`） */
const hubActive = useHubPanelActive("alerts");

const {
  rows,
  family,
  loading,
  saving,
  failed,
  listFilter,
  editIndex,
  editQueue,
  editorVisible,
  editorRow,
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
  saveDrafts,
  toggleRules,
  removeRule,
  removeProductRules,
  applyPreset,
  openEditor,
  nextInQueue,
  queueEdit
} = useAlertCenter();

/* 默认设置卡的计数：「口径说明放问号，不进页面正文」——正文只留一个数字。 */
const familyCountText = computed(() => `已单独设 ${configuredCount.value} 只`);

/**
 * 默认设置改过没保存 → 离开页面 / 切换面板前问一句（owner 2026-12-22 点名）。
 *
 * 守卫自带 `onBeforeRouteLeave`（接管「离开整页」这条路）；`familyDirty` 是快照比对
 * （载入 / 保存后归零），没改过不会打扰。切页签那条路由由下方 `useHubPanelGuard` 接管。
 */
const { confirmDiscard } = useUnsavedChangesGuard(() => familyDirty.value, {
  message: "默认设置改了但还没保存，离开后这些修改会丢掉。确定离开吗？",
  confirmButtonText: "放弃修改并离开",
  cancelButtonText: "留在这里"
});

/**
 * 单路由页签（2026-12-22 §14）后，切页签**不再触发** `onBeforeRouteLeave` ——
 * 上面的路由守卫只管「离开整页」。故再向壳登记一次：切走本面板前同样问一句，
 * 用户点「留在这里」时面板**不切换**（不留半截草稿状态的坑）。
 */
useHubPanelGuard(async () => confirmDiscard());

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
 * 2026-12-22 源 CNB #1877：池外标的也能直接设提醒（不再拦「请先加入自选」），
 * 从「在列表里展开行」改成「排成待设队列开抽屉」。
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
  queueEdit(supported);
  if (unsupported > 0) {
    ElMessage.info(`${unsupported} 只没有可比行情，已跳过`);
  }
}

/**
 * 保存抽屉里的规则草稿（页面只做编排：写成功且队列里还有下一只就切过去，否则关抽屉）。
 *
 * 分流口径（关掉已存在的走 PATCH、幅度类只在压住家庭默认时才落停用行）**只有一份实现**：
 * `alertRuleSave.saveAlertDrafts`——`useAlertCenter.saveDrafts` 只是注入本页两条通道
 * （带 `saving` 状态），产品详情页的快捷入口（#3934）用的是同一份。
 */
async function onSaveRow(
  row: WatchlistAlertOverviewRow,
  drafts: AlertRuleDraft[]
): Promise<void> {
  const result = await saveDrafts(row, drafts);
  if (!result.ok) {
    if (result.failure === "invalid-threshold") {
      ElMessage.warning("请填写有效的阈值");
    } else {
      ElMessage.error("保存失败，请稍后重试");
    }
    return;
  }
  ElMessage.success("提醒已保存");
  // 抽屉队列（源 CNB #1877）：还有下一只就切过去，否则关抽屉
  if (editIndex.value + 1 < editQueue.value.length) nextInQueue();
  else editorVisible.value = false;
}

/**
 * 单条启停：卡片把「单条」与「整卡」都收敛成同一个 `toggle-rules` 事件（ids 长度不同），
 * 这里只做一层薄转发，不在这里判状态。
 */
async function onToggleRules(ids: number[], isActive: boolean): Promise<void> {
  await toggleRules(ids, isActive);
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

onMounted(() => {
  void load();
  void loadHistory();
});
</script>

<template>
  <div class="ac-page">
    <Teleport v-if="hubActive" :to="`#${HUB_ACTION_SLOT_ID}`" defer>
      <el-button type="primary" size="large" @click="openAddDialog">
        <IconifyIconOffline icon="ep:plus" class="mr-1" />
        添加预警
      </el-button>
    </Teleport>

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
            :saving="saving"
            @open-editor="openEditor(row.item.key)"
            @toggle-rules="onToggleRules"
            @delete-rule="removeRule"
            @bulk-delete="removeProductRules(row)"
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

    <!-- 规则抽屉（2026-12-22，源 CNB #1877）：7 类阈值不再内联展开把卡片撑 400px+，
         点「设置」在右侧 560px 抽屉里改；自选速览抽屉的提醒区块也复用同一份字段组件 -->
    <AlertRuleDrawer
      v-model="editorVisible"
      :row="editorRow"
      :saving="saving"
      :index="editIndex"
      :total="editQueue.length"
      @save="editorRow && onSaveRow(editorRow, $event)"
      @next="nextInQueue()"
    />
  </div>
</template>

<style scoped lang="scss">
/* 列宽由单路由壳统一承担（--layout-content-width 一档，见 views/notifications/hub.vue），
   本面板不再自写 max-width / padding —— 三页此前各写 720 / 900 / 1400。 */
.ac-page {
  min-height: 100%;
}

.ac-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-standard);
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
