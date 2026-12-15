<script setup lang="ts">
// 批量修正内联面板（#1792；#3643 后续 拆成「分区批量 + 抽屉逐条」）。
//
// 本文件只做「编排」：顶部形态标签与全局动作、table 模式的引导、四种形态的分支
// （table / batch / single / none）、两个附属弹窗的开关。
// 逐条填写卡片的表单已挪进 BatchFixDrawer（右侧 560px），内联面板只留分类批量分区
// 与一个打开抽屉的入口——180px 内联高度里塞不下可用输入框是「没法输入」的根因。
import { computed, ref, watch } from "vue";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { useImportWizardContext } from "../composables/useImportWizardContext";
import BatchFixBatchSections from "./BatchFixBatchSections.vue";
import BatchFixDialogs from "./BatchFixDialogs.vue";
import BatchFixDrawer from "./BatchFixDrawer.vue";
import {
  autoFixableCountOf,
  modeLabelOf,
  singleScopeLabelOf
} from "./batchFixPanelModel";

const {
  activeFixMode,
  showFixDrawer,
  fixModeOverride,
  singleFixScope,
  singleFixRows,
  fixSectionRows,
  fixSectionCounts,
  reverseRepoRows,
  repoDetectBasis,
  filledRows,
  canUndo,
  undoLastFix,
  restoreOriginalPrice,
  skipCategory,
  autoFix,
  enrichingNav,
  hasFundRecordsForNav,
  fundRecordsCount,
  calculatedCount,
  showProblemOnly,
  toggleFixPanel
} = useImportWizardContext();

/** 可程序化自动处理的条目：mismatch 金额重算 + 基金净值抓取 + 已推算确认 */
const autoFixableCount = computed(() =>
  autoFixableCountOf(
    fixSectionCounts.value.mismatch,
    calculatedCount.value,
    hasFundRecordsForNav.value,
    fundRecordsCount.value
  )
);

const modeLabel = computed(() => modeLabelOf(activeFixMode.value));
const singleScopeLabel = computed(() =>
  singleScopeLabelOf(singleFixScope.value)
);

const isEmptyState = computed(
  () => activeFixMode.value === "none" && reverseRepoRows.value.length === 0
);

const singleResolvedHint = computed(
  () =>
    activeFixMode.value === "single" &&
    singleFixRows.value.length === 0 &&
    !isEmptyState.value
);

/** 错误行条数（table 模式引导用；批量态那条在 BatchFixBatchSections 内） */
const errorRowCount = computed(() => fixSectionCounts.value.error);

/** 进入逐条形态（≤10 条自动触发，或批量修完降到阈值以下）直接展开抽屉，不让用户再点一次入口。
    只在「切入 single」时开：用户主动关掉抽屉后不能被 watch 又弹回来。 */
watch(
  activeFixMode,
  (mode, prev) => {
    if (
      mode === "single" &&
      prev !== "single" &&
      singleFixRows.value.length > 0
    ) {
      showFixDrawer.value = true;
    }
  },
  { immediate: true }
);

function backToBatch() {
  fixModeOverride.value = null;
  singleFixScope.value = "all";
  showFixDrawer.value = false;
}

/** §4 第 4 条：把改动交回表格手动处理（table 态要顺手收起面板）。
    表格常驻，这里只有「切到问题视图 + 收起面板」两件事——按钮说「在表格中查看」，
    而不是「去完整表格」（后者会被读成还有另一个页面）。 */
function viewProblemRows() {
  showProblemOnly.value = true;
  toggleFixPanel();
}

const showFilledDialog = ref(false);
const showRepoDialog = ref(false);
</script>

<template>
  <div class="batch-fix-panel" data-fix-panel>
    <!-- 顶部动作行：形态标签 + 一键自动修复 + 全局撤销 + 收起（收起原先独占一行，收到这里省一整行）。
         层级规则：顶部是指挥区，不放实心 primary；实心主按钮每张分区卡最多一个。
         否则「自动修复」（面板级、作用面最大）会和分区里的「匹配基金代码」在 1cm 内
         争同一个注意力，两个饱和红并排＝没有主次。
         中间档本可用 `type="primary" plain`，但 theme.scss 为了 AA 对比度把
         `.el-button.el-button--primary` 提到 (0,2,0) 写死 `--el-button-bg-color`，
         把 EP 的 `is-plain` 压成实心（全站 24 处同样渲染成实心，见 issue），故此处不用 plain。 -->
    <div class="bf-actions bf-actions--top">
      <span v-if="modeLabel" class="bf-mode" :data-fix-mode="activeFixMode">
        {{ modeLabel }}
      </span>
      <el-button
        v-if="autoFixableCount > 0"
        size="small"
        :loading="enrichingNav"
        @click="autoFix"
      >
        <IconifyIconOffline icon="ep:magic-stick" class="mr-1" />
        自动修复可处理项
      </el-button>
      <el-button size="small" :disabled="!canUndo" @click="undoLastFix()">
        <IconifyIconOffline icon="ep:refresh-left" class="mr-1" />
        撤销上一步
      </el-button>
      <el-button class="bf-close-btn" size="small" text @click="toggleFixPanel">
        收起批量修正
      </el-button>
    </div>

    <!-- table 模式：全部为解析错误，面板内无可批量项（§4 第 4 条引导 + 跳过） -->
    <SoftBanner
      v-if="activeFixMode === 'table' && errorRowCount > 0"
      class="bf-alert"
      variant="warning"
      icon="ep:warning-filled"
    >
      <p>
        {{ errorRowCount }} 条解析错误无法在面板内修正，请到完整表格手动处理。
      </p>
      <div class="bf-alert-actions">
        <el-button size="small" @click="skipCategory(fixSectionRows.error)">
          跳过这 {{ errorRowCount }} 条
        </el-button>
        <el-button size="small" type="primary" @click="viewProblemRows">
          在表格中查看
        </el-button>
      </div>
    </SoftBanner>

    <!-- 分类批量修正：四分区（§5） -->
    <BatchFixBatchSections
      @open-filled="showFilledDialog = true"
      @open-repo="showRepoDialog = true"
    />

    <!-- 逐条修正：内联面板只留入口，填写在右侧抽屉（#3643 后续） -->
    <template v-if="activeFixMode === 'single'">
      <div class="bf-single-head">
        <span class="bf-single-title">
          逐条修正 — {{ singleScopeLabel }}（{{ singleFixRows.length }} 条）
        </span>
        <div class="bf-single-actions">
          <el-button
            v-if="fixModeOverride === 'single'"
            size="small"
            @click="backToBatch"
          >
            返回分类批量
          </el-button>
          <el-button
            type="primary"
            size="small"
            :disabled="singleFixRows.length === 0"
            @click="showFixDrawer = true"
          >
            打开逐条修正
          </el-button>
        </div>
      </div>

      <p v-if="singleResolvedHint" class="bf-empty">该范围内的问题已全部处理</p>
      <p v-else class="bf-empty">
        逐条填写数量 / 单价或补码请在右侧抽屉处理，不挤占表格高度
      </p>
    </template>

    <p v-if="isEmptyState" class="bf-empty">本批数据校验通过，无需修正</p>

    <BatchFixDrawer />

    <BatchFixDialogs
      v-model:filled-visible="showFilledDialog"
      v-model:repo-visible="showRepoDialog"
      :filled-rows="filledRows"
      :reverse-repo-rows="reverseRepoRows"
      :detect-basis="repoDetectBasis"
      @restore-original="restoreOriginalPrice"
    />
  </div>
</template>

<style scoped>
/* #1792：内联展开于摘要面板下方，自身是带底色的分区面板（布局尺寸由 PreviewStep 施加） */
.batch-fix-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 12px;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-panel);
}

.bf-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

/* 形态标签：与同行动作按钮同高（24px），否则一行里 28px 胶囊 + 24px 按钮会出现两种节奏 */
.bf-mode {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

/* 收起贴右：它是退出动作，不该和修复动作混在一起被误点 */
.bf-close-btn {
  margin-left: auto;
}

.bf-alert {
  margin: 0;
}

.bf-alert-actions {
  display: flex;
  gap: 8px;
  margin-top: 6px;
}

.bf-single-head {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
}

.bf-single-title {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.bf-single-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}

.bf-single-actions .el-button + .el-button {
  margin-left: 0;
}

.bf-empty {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
