<script setup lang="ts">
import { computed } from "vue";
import { useRouter } from "vue-router";
import { useImportWizardContext } from "../composables/useImportWizardContext";

const router = useRouter();

const {
  selectedLedgerId,
  ledgerType,
  ledgerTypeLabel,
  availableModes,
  goToUploadStep,
  goToManualEntry,
  openAiImport,
  goToLiabilityForm
} = useImportWizardContext();

// I-1：未选择账户时三张卡片整体禁用灰显，选中后亮起可点
const accountSelected = computed(() => !!selectedLedgerId.value);

// I-2：卡片文案按账户类型动态变化
const manualPreset = computed(() => {
  switch (ledgerType.value) {
    case "stock":
      return {
        title: "录入股票交割单",
        desc: "在网页表格中逐行录入股票交易记录"
      };
    case "fund":
    case "cash":
      return {
        title: "录入基金对账单",
        desc: "在网页表格中逐行录入基金交易记录"
      };
    case "bond":
      return {
        title: "录入可转债记录",
        desc: "在网页表格中逐行录入可转债交易"
      };
    default:
      return {
        title: "手动批量录入",
        desc: "没有文件？在网页表格中逐行快速录入交易记录"
      };
  }
});

const aiPreset = computed(() => {
  if (!accountSelected.value) {
    return "上传持仓/交易截图或粘贴文本，AI 识别后逐行核对入账";
  }
  return `上传${ledgerTypeLabel.value}截图或粘贴文本，AI 识别后逐行核对入账`;
});

function onUploadFile() {
  if (!accountSelected.value) return;
  goToUploadStep();
}

function onManualEntry() {
  if (!accountSelected.value) return;
  goToManualEntry();
}

function onAiImport() {
  if (!accountSelected.value) return;
  openAiImport();
}

function onLiability() {
  if (!accountSelected.value) return;
  goToLiabilityForm();
}

// 持仓快照导入：文件 / AI 两档跳过选账户步骤，后端自动归因决定账户归属
//（#1788 的「手动录入」分段才要求先选归属账户）
// 注意：路由经 formatTwoStageRoutes 拍平后注册为 /investment/holding-import，
// 用 name 跳转最稳妥（不依赖 path 层级，与 eaccount-import/ 内 goToReconcileCenter 同惯例）
function goToHoldingImport() {
  router.push({ name: "InvestmentHoldingImport" });
}

// 平台 logo 加载失败兜底：隐藏裂图，仅保留文字名
// （#1325 review：m.logo 指向 public/logos/*.svg，路径缺失时避免破图占位影响观感）
function onVendorLogoError(e: Event) {
  const img = e.target as HTMLImageElement | null;
  if (img) img.style.display = "none";
}
</script>

<template>
  <div class="import-mode-wrapper">
    <!-- #783 P1 步骤①：卡片区引导语，明确这一片是「数据来源」而非账户设置 -->
    <p class="mode-cards-title">请选择你的数据来源</p>
    <div class="import-mode-cards" :class="{ 'is-locked': !accountSelected }">
      <!-- 这些卡曾是 div @click：纯键盘用户无法进入导入流程（功能级阻断，#1834）。
           改用真 button —— 自带可聚焦、可访问名称与 Enter/Space 触发，
           比补 role + tabindex + @keydown 更彻底。样式重置见下方 .mode-card。
           「上传交易文件」原本只藏在「选账户自动跳步」里，取消跳步后必须显式成卡，
           否则用户选完账户反而没有进入上传步的路。 -->
      <button
        type="button"
        class="mode-card"
        :class="{ 'is-disabled': !accountSelected }"
        @click="onUploadFile"
      >
        <IconifyIconOffline icon="ep:upload-filled" class="mode-icon" />
        <h4 class="mode-title">上传交易文件</h4>
        <p class="mode-desc">
          上传券商 / 平台导出的交割单或对账单，逐行核对后入库
        </p>
      </button>

      <button
        type="button"
        class="mode-card"
        :class="{ 'is-disabled': !accountSelected }"
        @click="onManualEntry"
      >
        <IconifyIconOffline icon="ep:edit" class="mode-icon" />
        <h4 class="mode-title">{{ manualPreset.title }}</h4>
        <p class="mode-desc">{{ manualPreset.desc }}</p>
      </button>

      <button
        type="button"
        class="mode-card"
        :class="{ 'is-disabled': !accountSelected }"
        @click="onAiImport"
      >
        <IconifyIconOffline icon="ep:magic-stick" class="mode-icon" />
        <h4 class="mode-title">AI 截图/文本识别</h4>
        <p class="mode-desc">{{ aiPreset }}</p>
      </button>

      <button
        type="button"
        class="mode-card"
        :class="{ 'is-disabled': !accountSelected }"
        @click="onLiability"
      >
        <IconifyIconOffline icon="ep:document-add" class="mode-icon" />
        <h4 class="mode-title">录入负债 / 应收款</h4>
        <p class="mode-desc">记录信用卡、房贷等非交易类资产</p>
      </button>

      <!-- 持仓快照导入：跳过选账户步骤，后端自动归因决定账户归属，故不受 accountSelected 锁定 -->
      <button type="button" class="mode-card" @click="goToHoldingImport">
        <IconifyIconOffline icon="ep:document" class="mode-icon" />
        <h4 class="mode-title">导入持仓快照</h4>
        <p class="mode-desc">上传平台导出的持仓文件，自动归入对应账户</p>
      </button>
    </div>

    <!-- 支持导入来源：复用 useImportWizard.availableModes 的平台 logo，体现专业性 -->
    <div v-if="availableModes?.length" class="vendor-support">
      <span class="vendor-label">支持导入来源</span>
      <div class="vendor-logos">
        <div
          v-for="m in availableModes"
          :key="m.value"
          class="vendor-item"
          :title="m.label"
        >
          <img
            v-if="m.logo"
            :src="m.logo"
            class="vendor-logo"
            :alt="m.label"
            @error="onVendorLogoError"
          />
          <span class="vendor-name">{{ m.label }}</span>
        </div>
      </div>
    </div>

    <p v-if="!accountSelected" class="mode-cards-lock-hint">
      请先在上方选择导入账户，再选择录入方式
    </p>
  </div>
</template>

<style scoped>
.import-mode-wrapper {
  margin-top: 8px;
}

.mode-cards-title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 500;
  color: var(--text-secondary);
  text-align: center;
}

.import-mode-cards {
  display: flex;
  flex-wrap: wrap;
  gap: 20px;
  justify-content: center;
  margin-top: 32px;
}

.mode-card {
  display: block;
  width: 240px;
  max-width: 100%;
  padding: 32px 24px;

  /* 按钮元素重置（#1834）：div → button 后 UA 默认样式会继承进来，
     font/color 不继承会让卡片里的 h4 / p 与周围文案不同字号同色 */
  font: inherit;
  color: inherit;
  text-align: center;
  cursor: pointer;
  background: var(--bg-card);
  border: 2px solid var(--border-default);
  border-radius: var(--radius-lg);
  transition: all 0.3s ease;
}

/* 键盘焦点要与 hover 等价可辨（#1834）：原来只有 hover 态，键盘用户看不到焦点在哪 */
.mode-card:not(.is-disabled):focus-visible {
  border-color: var(--brand-700);
  box-shadow: var(--shadow-float);
  transform: translateY(-2px);
}

.mode-card:not(.is-disabled):hover {
  border-color: var(--brand-700);
  box-shadow: var(--shadow-float);
  transform: translateY(-2px);
}

.mode-card.is-disabled {
  cursor: not-allowed;
  box-shadow: none;
  opacity: 0.5;
}

.mode-icon {
  margin-bottom: 12px;
  font-size: var(--text-display);
  color: var(--brand-700);
}

.mode-title {
  margin: 0 0 8px;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.mode-desc {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.mode-cards-lock-hint {
  margin-top: 16px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  text-align: center;
}

.vendor-support {
  display: flex;
  flex-direction: column;
  gap: 12px;
  align-items: center;
  margin-top: 28px;
}

.vendor-label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.vendor-logos {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  justify-content: center;
}

.vendor-item {
  display: inline-flex;
  gap: 8px;
  align-items: center;
  padding: 8px 14px;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
}

.vendor-logo {
  width: 22px;
  height: 22px;
  object-fit: contain;
}

.vendor-name {
  font-size: var(--text-label);
  color: var(--text-secondary);
}
</style>
