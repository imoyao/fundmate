<template>
  <div
    class="manual-entry-page min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <!-- 页头与卡片同列：2026-12-08 收口到全站统一宽度（--layout-content-width /
         --space-standard），此前 768px 定宽让页头比其它页左移半个屏。 -->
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

        <!-- 模块零：套利待办（默认折叠，点标题栏展开——常驻展开会顶掉半屏表单） -->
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
          :can-create="!isSellLike && fundOpType !== 'convert'"
          @reload="loadLedgers"
        />

        <!-- ===== 模块二：操作类型切换 → ManualOpSwitch ===== -->
        <ManualOpSwitch
          v-if="selectedLedgerId"
          v-model:stock-op-type="stockOpType"
          v-model:fund-op-type="fundOpType"
          :ledger-type="currentLedgerType"
        />

        <!-- ===== 模块三：动态表单 ===== -->
        <ManualEntryEmpty v-if="!selectedLedgerId" />

        <div v-else class="flex flex-col gap-5">
          <ManualSectionTitle :index="3" title="填写" />
          <!-- 证券买入 -->
          <BuyForm
            v-if="
              (currentLedgerType === 'stock' && stockOpType === 'buy') ||
              (isFundLike(currentLedgerType) &&
                (fundOpType === 'subscribe' || fundOpType === 'drip'))
            "
            ref="buyFormRef"
            :ledgers="ledgers"
            :hide-account-select="true"
            :default-ledger-id="selectedLedgerId"
            show-venue-toggle
            :extra="fundOpType === 'drip' ? { reason: 'drip' } : undefined"
            @submit-success="onSubmitSuccess"
            @accounts-changed="loadLedgers"
          />
          <!-- 证券卖出 / 基金赎回 -->
          <SellForm
            v-else-if="
              (currentLedgerType === 'stock' && stockOpType === 'sell') ||
              (isFundLike(currentLedgerType) && fundOpType === 'redeem')
            "
            ref="sellFormRef"
            :ledgers="ledgers"
            :hide-account-select="true"
            :default-ledger-id="selectedLedgerId"
            :prefill-position-id="sellPrefillPositionId"
            @submit-success="onSubmitSuccess"
            @positions-loaded="sellableLedgerIds = $event"
          />
          <!-- 分红 / 红利再投 / 送股拆分 -->
          <DividendForm
            v-else-if="isDividendLike || isSplit"
            ref="dividendFormRef"
            :ledgers="ledgers"
            :hide-account-select="true"
            :default-ledger-id="selectedLedgerId"
            :mode="dividendMode"
            @submit-success="onSubmitSuccess"
          />
          <!-- 基金转换：三步向导 + 回执页（设计 docs/working-notes/fund-conversion-design-2026-10-17.md §6） -->
          <ConversionForm
            v-else-if="fundOpType === 'convert'"
            ref="conversionFormRef"
            :ledgers="ledgers"
            :default-ledger-id="selectedLedgerId"
            @done="onConversionDone"
            @positions-loaded="sellableLedgerIds = $event"
            @back="router.back()"
          />
          <!-- 债券兑付：到账净额口径（含利息与代扣税），与卖出的「价格 × 数量」不同 -->
          <BondRedeemForm
            v-else-if="isRedeemLike"
            ref="bondRedeemFormRef"
            :ledgers="ledgers"
            :default-ledger-id="selectedLedgerId"
            @submit-success="onSubmitSuccess"
          />
          <!-- 转托管：同一本账内场外 ⇄ 场内迁移份额（转托管设计 §4；自带提交按钮，
             与转换同理不走全局「确认记账」） -->
          <VenueTransferForm
            v-else-if="
              currentLedgerType === 'stock' && stockOpType === 'transfer'
            "
            ref="transferFormRef"
            :default-ledger-id="selectedLedgerId"
            :prefill-position-id="transferPrefillPositionId"
            @submit-success="onSubmitSuccess"
            @go-buy="stockOpType = 'buy'"
            @go-reconcile="
              router.push({
                name: 'ReconcileWorkbench',
                query: { task: 'repair' }
              })
            "
          />
          <!-- 未实现功能占位（当前仅防御性兜底：股票/基金操作均已分支覆盖） -->
          <div
            v-else
            class="py-8 text-center"
            :style="{ color: 'var(--text-tertiary-ink)' }"
          >
            <IconifyIconOffline icon="ep:box" class="text-4xl mb-2" />
            <p>{{ getFundOpLabel(fundOpType) }} 功能开发中</p>
          </div>
        </div>

        <!-- ===== 模块三点五：本次变更（后端预演的只读结果）=====
           放在表单与提交条之间：它解释的是「按下确认会发生什么」。
           值全部来自 `POST /api/positions/preview/`（真跑一遍写路径再回滚），
           前端不另算——两套算法分叉时，用户看到 A、落库是 B。 -->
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

        <!-- ===== 模块四：底部操作区 → ManualActionBar =====
           转换与转托管都自带提交（向导第 3 步 / 表单内按钮），全局「确认记账」整条隐藏。 -->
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
import { getFundOpLabel, isFundLike } from "./manualView/manualEntryModel";

defineOptions({ name: "ManualEntry" });

/** 错误行补录：读一次性快照 + provide 给表单 composable（见 design/error-row-prefill.md） */
const errorPrefill = useErrorPrefillFlow();

const router = useRouter();

// ── composables ──
const { ledgers, loadLedgers } = useQuickEntry({ autoLoad: true });

// ── 本地状态 ──
const selectedLedgerId = ref<number | null>(null);
/** 待办卡「先设账户、再设操作类型」，而 watch 下一帧才跑：靠它把意图带到首次初始化里 */
const prefillOp = ref<"transfer" | "sell" | null>(null);
const sellableLedgerIds = ref<number[]>([]);

const currentLedgerType = computed(() => {
  const ledger = ledgers.value.find(l => l.id === selectedLedgerId.value);
  return ledger?.ledger_type || null;
});

// 原始值走 useOpTypeSwitch 的返回值（原始 ref + 受守卫的 computed 都在那里）。

// 六个表单实例 + 「有没有填到一半的内容」→ useManualForms（#1891）
const {
  buyFormRef,
  sellFormRef,
  dividendFormRef,
  bondRedeemFormRef,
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
// 三个表单靠 v-if / v-else-if 互斥渲染，切 opType 会**直接销毁**已填的那个。
// 判定与确认逻辑收在 useOpTypeSwitch（切换动作本身不是路由离开，页面守卫拦不住）。
const { stockOpType, fundOpType, stockOpTypeRaw, fundOpTypeRaw } =
  useOpTypeSwitch({
    isFormDirty: () => isFormDirty.value,
    confirmDiscard
  });

// ── 套利待办（转托管 / 待卖出）：见 manualView/useTransferTodo ──
// 卡片点「转场内 / 去卖出」= 切账户 + 切操作类型 + 交出 prefill id，不重选基金。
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
    prefillOp.value = op;
    stockOpType.value = op;
  }
});

/** 账户类型表：只有证券账户能转托管（卡片据此置灰按钮并说明原因） */
const ledgerTypes = computed(() =>
  Object.fromEntries(ledgers.value.map(l => [l.id, l.ledger_type]))
);

// ── 操作派生（六切面）→ useManualOpDerived ──
// 模板用它们决定渲染哪个表单，脚本用它们决定「确认记账」走哪条通道；
// 同一份判定两处各写一遍会漂移（表现是「点了没反应」或提交错通道），故收成一处。
const {
  isSellLike,
  isRedeemLike,
  isDividendLike,
  isSplit,
  dividendMode,
  opTypeComputed,
  tradableLedgers
} = useManualOpDerived({
  currentLedgerType,
  stockOpType,
  fundOpType,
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
  fundOpType,
  stockOpType
});

/** 页头右上角上下文（哪个账户、在记什么）→ useManualPageContext（腾 400 行门禁体量） */
const pageContext = useManualPageContext({
  selectedLedgerId,
  ledgers,
  currentLedgerType,
  stockOpType,
  fundOpType
});

/** 记完一笔的内联回执（替代模态二次确认，见 ManualSavedReceipt） */
const justSaved = ref(false);

const { onSubmitSuccess, onConversionDone } = useManualSubmitActions({
  reloadTodos: () => void reloadAfterSubmit(),
  resetForms,
  resetPreview: resetImpact,
  justSaved,
  resetConversion: () => conversionFormRef.value?.resetForm()
});

// ── 方法 / 生命周期 watch → useManualPageWatchers（腾 400 行门禁体量）──
useManualPageWatchers({
  selectedLedgerId,
  ledgers,
  prefillLedgerId: computed(() => errorPrefill.data.value?.ledgerId ?? null),
  stockOpTypeRaw,
  fundOpTypeRaw,
  prefillOp,
  stockOpType,
  fundOpType,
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
