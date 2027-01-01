<template>
  <div
    class="manual-entry-page min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <div class="manual-shell flex flex-col">
      <!-- 顶部导航与标题（右上角带当前上下文）→ ManualPageHeader -->
      <ManualPageHeader :context="pageContext" @back="router.back()" />

      <!-- 主体录入卡片：宽度跟随 .manual-shell，单一列表单不再另封定宽 -->
      <div
        class="rounded-xl p-6 sm:p-8 flex flex-col gap-6"
        :style="{
          backgroundColor: 'var(--bg-card)',
          border: '1px solid var(--border-default)',
          boxShadow: 'var(--shadow-raised)'
        }"
      >
        <!-- 错误行补录提示条：仅从连接器「去手动记账补录」跳来时出现 -->
        <ErrorPrefillBanner
          v-if="errorPrefill.visible.value && errorPrefill.data.value"
          :data="errorPrefill.data.value"
          @clear="errorPrefill.clear()"
        />

        <TransferTodoCard
          :pending="pendingTransfer"
          :ready="readyToSell"
          :loading="todoLoading"
          :ledger-types="ledgerTypes"
          @transfer="startTransfer"
          @sell="startSell"
          @dismiss="dismissTodo"
        />

        <!-- ===== 模块一：账户选择区 → ManualAccountBar ===== -->
        <ManualAccountBar
          v-model:selected-ledger-id="selectedLedgerId"
          :options="tradableLedgers"
          :can-create="!isSellLike && opCode !== 'fund_convert'"
          @reload="loadLedgers"
        />

        <!-- ===== 模块二：操作类型切换 → ManualOpSwitch ===== -->
        <ManualOpSwitch
          v-if="selectedLedgerId"
          v-model:op-code="opCode"
          :layout="layout"
        />

        <!-- ===== 模块三：动态表单 ===== -->
        <ManualEntryEmpty v-if="!selectedLedgerId" />
        <div v-else class="flex flex-col gap-5">
          <ManualSectionTitle :index="3" title="填写" />
          <!-- 买入（证券买入 / 基金申购·认购 / 定投申购） -->
          <BuyForm
            v-if="formKind === 'buy'"
            ref="buyFormRef"
            :ledgers="ledgers"
            :hide-account-select="true"
            :default-ledger-id="selectedLedgerId"
            show-venue-toggle
            :plan-picker="opCode === 'fund_drip'"
            :extra="opCode === 'fund_drip' ? { reason: 'drip' } : undefined"
            :op-type="buyOpType"
            @submit-success="onSubmitSuccess"
            @accounts-changed="loadLedgers"
          />
          <!-- 卖出（证券卖出 / 基金赎回） -->
          <SellForm
            v-else-if="formKind === 'sell'"
            ref="sellFormRef"
            :ledgers="ledgers"
            :hide-account-select="true"
            :default-ledger-id="selectedLedgerId"
            :prefill-position-id="sellPrefillPositionId"
            @submit-success="onSubmitSuccess"
            @positions-loaded="sellableLedgerIds = $event"
          />
          <!-- 分红 / 红利再投 / 送股拆分（同一张表单，按 mode 切子模式） -->
          <DividendForm
            v-else-if="isDividendForm"
            ref="dividendFormRef"
            :ledgers="ledgers"
            :hide-account-select="true"
            :default-ledger-id="selectedLedgerId"
            :mode="dividendMode"
            @submit-success="onSubmitSuccess"
          />
          <!-- 基金转换：三步向导 + 回执页（设计 docs/working-notes/fund-conversion-design-2026-10-17.md §6） -->
          <ConversionForm
            v-else-if="formKind === 'fund_convert'"
            ref="conversionFormRef"
            :ledgers="ledgers"
            :default-ledger-id="selectedLedgerId"
            @done="onConversionDone"
            @positions-loaded="sellableLedgerIds = $event"
            @back="router.back()"
          />
          <BondRedeemForm
            v-else-if="formKind === 'bond_redeem'"
            ref="bondRedeemFormRef"
            :ledgers="ledgers"
            :default-ledger-id="selectedLedgerId"
            @submit-success="onSubmitSuccess"
          />
          <!-- 可转债转股：债→正股联动，账面价值结转（自带提交按钮，不走全局确认） -->
          <BondConvertForm
            v-else-if="formKind === 'bond_convert'"
            ref="bondConvertFormRef"
            :ledgers="ledgers"
            :default-ledger-id="selectedLedgerId"
            @submit-success="onSubmitSuccess"
          />
          <VenueTransferForm
            v-else-if="formKind === 'transfer'"
            ref="transferFormRef"
            :default-ledger-id="selectedLedgerId"
            :prefill-position-id="transferPrefillPositionId"
            @submit-success="onSubmitSuccess"
            @go-buy="opCode = 'buy'"
            @go-reconcile="onGoReconcile"
          />
          <div
            v-else
            class="py-8 text-center"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            <IconifyIconOffline icon="ep:box" class="text-4xl mb-2" />
            <p>{{ placeholderText }}</p>
          </div>
        </div>

        <!-- 本次变更：后端预演（POST /api/positions/preview/）的只读结果 -->
        <ImpactPreviewStrip
          v-if="canSubmitGlobally"
          :preview="impactPreview"
          :loading="impactLoading"
        />

        <!-- 记完一笔的内联回执 → ManualSavedReceipt（原先的模态二次确认已退化掉） -->
        <ManualSavedReceipt
          v-if="justSaved"
          @back="router.back()"
          @dismiss="justSaved = false"
        />

        <!-- 底部操作区：转换/转托管/兑付/转股自带提交时隐藏全局确认 -->
        <ManualActionBar
          v-if="canSubmitGlobally"
          :submitting="submitting"
          @cancel="router.back()"
          @submit="coreHandleSubmit"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from "vue";
import { useRouter } from "vue-router";
import { IconifyIconOffline } from "@/components/ReIcon";
import BuyForm from "@/components/QuickEntry/BuyForm.vue";
import SellForm from "@/components/QuickEntry/SellForm.vue";
import DividendForm from "./DividendForm.vue";
import BondConvertForm from "./BondConvertForm.vue";
import BondRedeemForm from "./BondRedeemForm.vue";
import ConversionForm from "./ConversionForm.vue";
import VenueTransferForm from "./VenueTransferForm.vue";
import TransferTodoCard from "./manualView/TransferTodoCard.vue";
import { useTransferTodo } from "./manualView/useTransferTodo";
import { useOpTypeSwitch } from "./manualView/useOpTypeSwitch";
import ManualPageHeader from "./manualView/ManualPageHeader.vue";
import ManualAccountBar from "./manualView/ManualAccountBar.vue";
import ManualOpSwitch from "./manualView/ManualOpSwitch.vue";
import ManualEntryEmpty from "./manualView/ManualEntryEmpty.vue";
import ManualActionBar from "./manualView/ManualActionBar.vue";
import ManualSectionTitle from "./manualView/ManualSectionTitle.vue";
import ManualSavedReceipt from "./manualView/ManualSavedReceipt.vue";
import ErrorPrefillBanner from "./manualView/ErrorPrefillBanner.vue";
import ImpactPreviewStrip from "./manualView/ImpactPreviewStrip.vue";
import { useManualForms } from "./manualView/useManualForms";
import { useManualOpCatalog } from "./manualView/useManualOpCatalog";
import { useManualImpactPreview } from "./manualView/useManualImpactPreview";
import { useManualSubmitActions } from "./manualView/useManualSubmitActions";
import { useErrorPrefillFlow } from "./manualView/useErrorPrefillFlow";
import {
  useQuickEntry,
  useQuickEntrySubmit
} from "@/composables/useQuickEntry";
import { useUnsavedChangesGuard } from "@/composables/useUnsavedChangesGuard";
import { useManualOpDerived } from "./manualView/useManualOpDerived";
import { useManualPageContext } from "./manualView/useManualPageContext";
import { useManualPageWatchers } from "./manualView/useManualPageWatchers";

defineOptions({ name: "ManualEntry" });

/** 错误行补录：读一次性快照 + provide 给表单 composable（见 design/error-row-prefill.md） */
const errorPrefill = useErrorPrefillFlow();
const router = useRouter();

// ── composables ──
const { ledgers, loadLedgers } = useQuickEntry({ autoLoad: true });

// ── 本地状态 ──
const selectedLedgerId = ref<number | null>(null);
const sellableLedgerIds = ref<number[]>([]);

const currentLedgerType = computed(() => {
  const ledger = ledgers.value.find(l => l.id === selectedLedgerId.value);
  return ledger?.ledger_type || null;
});

// 操作集来自后端目录（M29/P3）：按当前账户组取、缓存、降级空集；不再维护前端操作数组。
const {
  operations,
  loading: catalogLoading,
  failed: catalogFailed,
  layout
} = useManualOpCatalog({ currentLedgerType });

// 六个表单实例 + 「有没有填到一半的内容」→ useManualForms（#1891）
const {
  buyFormRef,
  sellFormRef,
  dividendFormRef,
  bondRedeemFormRef,
  bondConvertFormRef,
  conversionFormRef,
  transferFormRef,
  isDirty: isFormDirty
} = useManualForms();

// 守卫内部自己注册 onBeforeRouteLeave，调用方无需接线；
// `confirmDiscard` 要解构出来给「切换操作类型」用（第二步）——它不是路由离开，
// onBeforeRouteLeave 拦不住 v-if 销毁表单。
const { confirmDiscard } = useUnsavedChangesGuard(() => isFormDirty.value, {
  message: "记账表单已填写，确定放弃吗？"
});

// ── 切换操作类型也要问一次（#1891 第二步）──
// 表单靠 v-if / v-else-if 互斥渲染，切操作码会**直接销毁**已填的那个。
// 判定与确认逻辑收在 useOpTypeSwitch（切换动作本身不是路由离开，页面守卫拦不住）。
const { opCode, opCodeRaw } = useOpTypeSwitch({
  isFormDirty: () => isFormDirty.value,
  confirmDiscard
});

// ── 套利待办（转托管 / 待卖出）：见 manualView/useTransferTodo ──
// 卡片点「转场内 / 去卖出」= 切账户 + 切操作码 + 交出 prefill id，不重选基金。
const {
  pendingTransfer,
  readyToSell,
  loading: todoLoading,
  transferPrefillPositionId,
  sellPrefillPositionId,
  reload: reloadTodos,
  reloadAfterSubmit,
  dismiss: dismissTodo,
  startTransfer,
  startSell
} = useTransferTodo({
  setLedgerId: id => {
    selectedLedgerId.value = id;
  },
  setStockOp: op => {
    opCode.value = op;
  }
});

/** 账户类型表：只有证券账户能转托管（卡片据此置灰按钮并说明原因） */
const ledgerTypes = computed(() =>
  Object.fromEntries(ledgers.value.map(l => [l.id, l.ledger_type]))
);

// ── 操作派生（表单派发 / 卖出类 / 分组 / 提交通道）→ useManualOpDerived ──
// 模板用它们决定渲染哪张表单，脚本用它们决定「确认记账」走哪条通道；
// 同一份判定两处各写一遍会漂移（表现是「点了没反应」或提交错通道），故收成一处。
const {
  formKind,
  isSellLike,
  isDividendForm,
  dividendMode,
  buyOpType,
  opTypeComputed,
  tradableLedgers,
  placeholderText
} = useManualOpDerived({
  currentLedgerType,
  opCode,
  operations,
  catalogLoading,
  catalogFailed,
  ledgers,
  sellableLedgerIds
});

const {
  submitting,
  handleSubmit: coreHandleSubmit,
  resetForms
} = useQuickEntrySubmit(
  opTypeComputed,
  buyFormRef,
  sellFormRef,
  dividendFormRef,
  bondRedeemFormRef
);

// ── 本次变更预览（后端预演）→ useManualImpactPreview ──
const {
  previewPayload,
  preview: impactPreview,
  loading: impactLoading,
  resetPreview: resetImpact,
  canSubmitGlobally
} = useManualImpactPreview({
  forms: () => [
    buyFormRef.value,
    sellFormRef.value,
    dividendFormRef.value,
    bondRedeemFormRef.value
  ],
  selectedLedgerId,
  opCode
});

/** 页头右上角上下文（哪个账户、在记什么）→ useManualPageContext（腾 400 行门禁体量） */
const pageContext = useManualPageContext({
  selectedLedgerId,
  ledgers,
  operations,
  opCode
});

/** 记完一笔的内联回执（替代模态二次确认，见 ManualSavedReceipt） */
const justSaved = ref(false);
const { onSubmitSuccess, onConversionDone, onGoReconcile } =
  useManualSubmitActions({
    reloadTodos: () => void reloadAfterSubmit(),
    resetForms,
    resetPreview: resetImpact,
    justSaved,
    resetConversion: () => conversionFormRef.value?.resetForm(),
    selectedLedgerId
  });

// ── 方法 / 生命周期 watch → useManualPageWatchers（腾 400 行门禁体量）──
useManualPageWatchers({
  selectedLedgerId,
  ledgers,
  prefillLedgerId: computed(() => errorPrefill.data.value?.ledgerId ?? null),
  currentLedgerType,
  operations,
  opCodeRaw,
  isSellLike,
  sellableLedgerIds,
  previewPayload,
  justSaved,
  reloadTodos: () => reloadTodos()
});
</script>

<style scoped>
.manual-entry-page {
  padding-bottom: var(--space-section);
  font-family: var(
    --font-sans,
    "PingFang SC",
    "Hiragino Sans GB",
    "Microsoft YaHei",
    sans-serif
  );
}

/* 页头、卡片与其它页面同宽同内边距（#1501 / #1506 的单一来源） */
.manual-shell {
  max-width: var(--layout-content-width);
  padding: 0 var(--space-standard);
  margin: 0 auto;
}

/* 账户下拉回到输入基线契约的常规外观（design.md #1772）：
   旧版在这里用 :deep 清掉底色 / 描边 / 阴影，把 select 变成"一片无边界文字"，
   与同屏其它输入框不是同一种东西——「页面侧只允许覆盖令牌或纯几何 :deep」。 */
:deep(.el-button--primary) {
  height: 40px;
}
</style>
