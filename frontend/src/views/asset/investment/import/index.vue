<script setup lang="ts">
import FundMatchDrawer from "./components/FundMatchDrawer.vue";
import AiImportModal from "./components/AiImportModal.vue";
import LedgerSelectStep from "./components/LedgerSelectStep.vue";
import UploadStep from "./components/UploadStep.vue";
import PreviewStep from "./components/PreviewStep.vue";
import ResultStep from "./components/ResultStep.vue";
import ImportSteps from "./components/ImportSteps.vue";
import CreateLedgerDialog from "./components/CreateLedgerDialog.vue";
import LeaveGuardDialog from "./components/LeaveGuardDialog.vue";
import SellGapDialog from "./components/SellGapDialog.vue";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { computed, ref, watch } from "vue";
import { useImportWizard } from "./composables/useImportWizard";
import { useSellGapConfirm } from "./composables/useSellGapConfirm";
import { useImportLeaveGuard } from "./composables/useImportLeaveGuard";
import { provideWizard } from "./composables/useImportWizardContext";

// D152 第 4 点：卖出前兜底——提交前先问「这些卖出是不是场外转来的」，确认后补真实两腿。
// 必须在 useImportWizard 之前建好，因为向导在提交前会 await 它（见 confirmImport）。
const {
  visible: gapDialogVisible,
  proposals: gapProposals,
  submitting: gapSubmitting,
  guardBeforeImport,
  confirmAndTransfer,
  proceedAsIs,
  abort: abortGapDialog
} = useSellGapConfirm();

const wizard = useImportWizard({ guardBeforeImport });
provideWizard(wizard);

const {
  currentStep,
  steps,
  showMatchDrawer,
  missingFundNames,
  previewData,
  onMatchComplete,
  showAiModal,
  selectedLedgerId,
  onAiRowsFound,
  devMode,
  devJump,
  draftBannerVisible,
  pendingDraftMeta,
  restoreDraft,
  discardCurrentDraft
} = wizard;

// #1789：离开守卫——有未保存修改时才弹三选（保存后离开 / 丢弃 / 取消）
const {
  leaveDialogVisible,
  onLeaveSave,
  onLeaveDiscard,
  onLeaveCancel,
  onLeaveDialogVisibleChange
} = useImportLeaveGuard(wizard);

// 调试快进面板：仅开发环境可见；勾选后跳到预览/结果时注入模拟数据
const withMock = ref(false);

/**
 * 调试面板的展开态（#2836）。
 *
 * 默认展开（开发时常用），但必须能收起——它固定在右下角，展开时正好盖住底栏的
 * 「确认导入」。收起状态记进 sessionStorage：关一次就一直是收起的，不用每次进
 * 页面再关一遍。
 */
const DEV_PANEL_KEY = "import.devJumpPanel.open";
const devPanelOpen = ref(sessionStorage.getItem(DEV_PANEL_KEY) !== "0");
watch(devPanelOpen, open => {
  sessionStorage.setItem(DEV_PANEL_KEY, open ? "1" : "0");
});

/**
 * 「工作步」= 预览（2）/ 结果（3）。
 *
 * 前两步是解释型页面（要标题与说明告诉用户这一步在干什么），后两步是工作台：
 * 用户此刻只想看数据、改数据。而那块页头（大标题 + 副标题 + 居中步骤条）实测占约
 * 195px，修正面板一展开就把表格顶到折叠线以下——「面板与表格同屏」形同虚设。
 * 故进入工作步后页头退场、步骤条只留一排细字（上下留白压到 8px），把高度让给表格。
 */
const isWorkingStep = computed(() => currentStep.value >= 2);
</script>

<template>
  <div class="inventory-page" :class="{ 'is-working-step': isWorkingStep }">
    <header v-if="!isWorkingStep" class="import-header">
      <h1 class="import-title">导入交易</h1>
      <p class="import-subtitle">
        从券商或表格文件批量导入交易记录，支持自动识别与人工核对。
      </p>
    </header>

    <!-- #1239 草稿层：同域（C）草稿恢复 Banner，不弹窗打断。
         #2724 起壳由 SoftBanner 承担（与 EaccountDraftBanner 同构）；
         class 保留 e2e 锚点（import-draft spec 的 `.draft-banner`） -->
    <SoftBanner
      v-if="draftBannerVisible && pendingDraftMeta"
      class="draft-banner"
      variant="info"
      icon="ep:edit-pen"
    >
      <div class="draft-banner-text">
        发现{{ pendingDraftMeta.savedAt ? "未完成" : "" }}的导入草稿（{{
          pendingDraftMeta.rowCount
        }}
        条记录），是否继续？
      </div>
      <template #actions>
        <el-button size="small" type="primary" @click="restoreDraft">
          恢复草稿
        </el-button>
        <el-button size="small" text @click="discardCurrentDraft">
          丢弃
        </el-button>
      </template>
    </SoftBanner>

    <!-- 步骤条：2026-11-03 由 `el-steps :simple` 换成本地组件（原因见 ImportSteps.vue 头注释） -->
    <ImportSteps
      class="import-steps"
      :steps="steps"
      :current="currentStep"
      :clickable="devMode"
      @jump="i => devMode && devJump(i, withMock)"
    />

    <div class="step-content">
      <LedgerSelectStep v-if="currentStep === 0" />
      <UploadStep v-else-if="currentStep === 1" />
      <PreviewStep v-else-if="currentStep === 2" />
      <ResultStep v-else />
    </div>

    <!-- 调试快进面板：仅开发环境可见（`devMode = import.meta.env.DEV`，生产构建里
         该常量被静态替换为 false，整块连同事件一起被 tree-shake 掉），跳过前序步骤
         直达目标步骤。
         #2836：原来它是常驻的 280px 浮层，固定右下角，正好压住底栏「确认导入」——
         开发时点不到按钮。改为可收起：收起后只剩一个 40×24 的小胶囊，且上移到
         底栏上方，状态记在 sessionStorage（关一次就一直是收起的）。 -->
    <button
      v-if="devMode && !devPanelOpen"
      type="button"
      class="dev-jump-fab"
      title="打开调试快进面板"
      @click="devPanelOpen = true"
    >
      DEV
    </button>
    <div v-else-if="devMode" class="dev-jump-panel">
      <div class="dev-jump-head">
        <span class="dev-jump-title">调试快进（DEV）</span>
        <button
          type="button"
          class="dev-jump-close"
          aria-label="收起调试面板"
          @click="devPanelOpen = false"
        >
          ×
        </button>
      </div>
      <div class="dev-jump-row">
        <el-button size="small" @click="devJump(0)">步骤1 选账户</el-button>
        <el-button size="small" @click="devJump(1)">步骤2 上传</el-button>
        <el-button size="small" @click="devJump(2, withMock)"
          >步骤3 预览</el-button
        >
        <el-button size="small" @click="devJump(3, withMock)"
          >步骤4 结果</el-button
        >
      </div>
      <label class="dev-jump-check">
        <input v-model="withMock" type="checkbox" />
        跳到预览/结果时注入模拟数据
      </label>
      <div class="dev-jump-hint">模拟数据仅用于查看布局，确认导入会写库</div>
    </div>

    <FundMatchDrawer
      :visible="showMatchDrawer"
      :missing-fund-names="missingFundNames"
      :preview-data="previewData"
      @match-complete="onMatchComplete"
    />
    <AiImportModal
      v-model="showAiModal"
      :ledger-id="selectedLedgerId"
      @rows-found="onAiRowsFound"
    />

    <CreateLedgerDialog />

    <!-- D152 第 4 点：卖出前兜底（关掉 = 不导入；两个按钮各自明确语义） -->
    <SellGapDialog
      :visible="gapDialogVisible"
      :proposals="gapProposals"
      :submitting="gapSubmitting"
      @confirm="confirmAndTransfer"
      @proceed="proceedAsIs"
      @abort="abortGapDialog"
    />

    <!-- #1789 离开确认：仅在有未保存修改时出现；X / ESC 关闭等价于取消 -->
    <LeaveGuardDialog
      :visible="leaveDialogVisible"
      @update:visible="onLeaveDialogVisibleChange"
      @save="onLeaveSave"
      @discard="onLeaveDiscard"
      @cancel="onLeaveCancel"
    />
  </div>
</template>

<style scoped>
.import-header {
  margin-bottom: 24px;
}

.import-title {
  margin: 0 0 8px;
  font-size: var(--text-display);
  font-weight: 300;
  color: var(--text-primary);
}

.import-subtitle {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

/* #1239 草稿恢复 Banner：壳由 SoftBanner info 承担（#2724），只保留正文排版。
   删除的本地壳样式：display/gap/align-items/padding/margin/background/border/radius
   以及 `.draft-banner-icon`（--brand-700 直调，属 tech-debt 违规项，随壳一并消除）。 */
.draft-banner-text {
  flex: 1;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.import-steps {
  margin-bottom: 32px;
}

/* 工作步（预览 / 结果）：页头已退场，步骤条只留一排细字，把高度让给表格 */
.inventory-page.is-working-step .import-steps {
  margin-bottom: 8px;
}

.dev-jump-panel {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 1000;
  max-width: 280px;
  padding: 12px 14px;
  font-size: var(--text-small);
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  box-shadow: 0 4px 16px rgb(0 0 0 / 12%);
}

.dev-jump-head {
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.dev-jump-close {
  padding: 0 2px;
  font-size: var(--text-body);
  line-height: 1;
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: none;
  border: none;
}

.dev-jump-close:hover {
  color: var(--text-primary);
}

/* 收起态：小胶囊，且上移到「确认导入」上方，避免压住底栏按钮 */
.dev-jump-fab {
  position: fixed;
  right: 12px;
  bottom: 76px;
  z-index: 1000;
  width: 44px;
  height: 24px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  cursor: pointer;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: 999px;
  opacity: 0.6;
}

.dev-jump-fab:hover {
  color: var(--text-primary);
  opacity: 1;
}

.dev-jump-title {
  font-weight: 600;
  color: var(--text-primary);
}

.dev-jump-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.dev-jump-check {
  display: flex;
  gap: 4px;
  align-items: center;
  margin-top: 8px;
  color: var(--text-secondary);
}

.dev-jump-hint {
  margin-top: 6px;
  color: var(--text-tertiary-ink);
}
</style>

<style>
@keyframes spin {
  from {
    transform: rotate(0deg);
  }

  to {
    transform: rotate(360deg);
  }
}

@keyframes ledger-flash {
  0% {
    background-color: var(--brand-100);
  }

  100% {
    background-color: transparent;
  }
}

.el-message--error {
  --el-message-text-color: var(--color-danger);
}

.text-error {
  color: var(--color-danger);
}
</style>
