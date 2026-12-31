<template>
  <!-- 抽屉不占文档流；域面板写路径零重写；内嵌弹窗经 useNestedDialog 关自身遮罩 -->
  <AppDrawer
    :model-value="open"
    :nested-open="nestedDialogOpen"
    class="recon-detail-drawer"
    @update:model-value="onVisibility"
  >
    <template #header>
      <ReconDetailHeader
        :item="drawerItem"
        :domain="detailDomain"
        :stage="activeStage"
      />
    </template>

    <div v-loading="detailLoading" class="recon-detail__body">
      <!-- ① 来龙去脉：差异类型 / 账本 / 差额 / 发现时间；产品标识只在头部说一次 -->
      <ReconContextPanel :item="drawerItem" />

      <!-- ② 投资轨迹（公共 TransactionTable）。recon-symbol-allow：symbol 只作流水查询条件，不渲染成标题。 -->
      <!-- 快照态（#3963）不渲染轨迹：这一块能就地改 / 删流水 -->
      <ReconInvestmentTrail
        v-if="trail && !ctx.writesBlocked"
        :symbol="trail.symbol"
        :ledger-id="trail.ledgerId"
        :product-name="drawerItem?.title"
        @changed="emit('refresh', 'trail')"
      />

      <SoftBanner v-if="detailError" variant="warning" icon="ep:warning">
        {{ detailError }}
        <template #actions>
          <el-button size="small" @click="emit('refresh', errorKey)">
            重新加载
          </el-button>
        </template>
      </SoftBanner>

      <!-- 快照态（#3963）：写入口整个收起（不是逐个按钮禁用，否则新加的写按钮会漏网），
           只留只读的来龙去脉；刷新一结束即恢复。 -->
      <template v-if="!ctx.writesBlocked">
        <!-- 单条/单组动作统一放在抽屉底部固定栏（AppDrawer #footer）；这里只保留域面板 -->
        <template v-if="!drawerItem || detailDomain === 'F'">
          <DomainBDiscTable
            v-if="detailDomain === 'B'"
            :items="ctx.bDiscs"
            :loading="ctx.loading"
            @supplement="emit('supplement', $event)"
            @recompute="emit('recompute', $event)"
            @ignore="(row, permanent) => emit('ignore', row, permanent)"
          />
          <template v-else-if="detailDomain === 'C'">
            <div v-if="entry" class="domain-entry">
              <div class="domain-entry__text">
                <p class="domain-entry__title">{{ entry.title }}</p>
                <p class="domain-entry__hint">{{ entry.hint }}</p>
              </div>
              <div class="domain-entry__actions">
                <el-button
                  v-for="(link, i) in entry.links"
                  :key="i"
                  :type="i === 0 ? 'primary' : 'default'"
                  :plain="i === 0"
                  @click="emit('goTo', link.to)"
                >
                  {{ link.label }}
                </el-button>
              </div>
            </div>
            <DomainBDiscTable
              :items="ctx.cDiscs"
              :loading="ctx.loading"
              empty-text="暂无缺流水的持仓"
              @supplement="emit('supplement', $event)"
              @recompute="emit('recompute', $event)"
              @ignore="(row, permanent) => emit('ignore', row, permanent)"
            />
          </template>
          <EAccountDomainPanel
            v-else-if="detailDomain === 'A'"
            :items="ctx.eItems"
            :loading="ctx.eLoading"
            :acting="ctx.eActing"
            @cover="emit('eaccountCover', $event)"
            @ignore="emit('eaccountIgnore', $event)"
          />
          <DomainDGhostTable
            v-else-if="detailDomain === 'D'"
            :items="ctx.ghostGroups"
            :ignored-items="ctx.ghostIgnored"
            :loading="ctx.ghostLoading"
            :deleting-id="ctx.ghostDeletingId"
            :undoing-id="ctx.ghostUndoingId"
            @ignore="emit('ghostIgnore', $event)"
            @undo-ignore="emit('ghostUndoIgnore', $event)"
            @delete-txn="emit('ghostDeleteTxn', $event)"
          />
          <DomainEDividendTaxTable
            v-else-if="detailDomain === 'E'"
            :items="ctx.taxItems"
            :total-cents="ctx.taxTotalCents"
            :pending-count="ctx.taxPendingCount"
            :deferred-count="ctx.taxDeferredCount"
            :exempt-count="ctx.taxExemptCount"
            :loading="ctx.taxLoading"
            @recorded="emit('refresh', 'tax')"
          />
          <ReconStagePanel
            v-else-if="detailDomain === 'F' && !isSettleCleared"
            ref="stagePanelRef"
            :stage="activeStage"
            :buckets="stageBuckets"
            :loading="ctx.danglingLoading"
            :error="ctx.errors.dangling ?? ''"
            @update:focus-item="focusItem = $event"
            @refresh="emit('refresh', $event)"
            @retry="emit('refresh', 'dangling')"
          />
          <DomainGOrphanLedger
            v-else-if="detailDomain === 'G'"
            :data="ctx.orphanLedgers"
            :loading="ctx.orphanLoading"
            :error="ctx.errors.orphan ?? ''"
            @submitted="emit('refresh', 'orphan')"
            @retry="emit('refresh', 'orphan')"
          />
          <p v-else class="recon-detail__hint">
            这条待办的处理入口在下方按钮，选中的来源没有需要展开的记录表。
          </p>
        </template>
      </template>
      <p v-else class="recon-detail__hint">正在核对最新数据，稍后即可处理。</p>
    </div>

    <UnownedReattachDialog
      v-model="reattachVisible"
      :group="reattachGroup"
      @done="emit('refresh', 'dangling')"
    />

    <template v-if="showFooter" #footer>
      <div class="recon-detail__footer">
        <div v-if="focusItem" class="recon-detail__footer-back">
          <el-button @click="backToStage">
            <IconifyIconOffline
              icon="ep:arrow-left"
              class="recon-detail__back-icon"
            />
            返回阶段列表
          </el-button>
        </div>
        <ReconItemAction
          v-if="footerItem"
          :item="footerItem"
          @supplement="emit('supplement', $event)"
          @recompute="emit('recompute', $event)"
          @ignore="(row, permanent) => emit('ignore', row, permanent)"
          @fix-dangling="emit('fixDangling', $event)"
          @eaccount-cover="emit('eaccountCover', $event)"
          @eaccount-ignore="emit('eaccountIgnore', $event)"
          @ghost-ignore="emit('ghostIgnore', $event)"
          @ghost-undo-ignore="emit('ghostUndoIgnore', $event)"
          @dividend-action="(key, row) => emit('dividendAction', key, row)"
          @go-to="emit('goTo', $event)"
          @fix-orphan="emit('fixOrphan', $event)"
          @clear-share="emit('clearShare', $event)"
          @reattach="openReattach"
          @settle-undo="emit('settleUndo', $event)"
          @refresh="emit('refresh', $event)"
        />
      </div>
    </template>
  </AppDrawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import AppDrawer from "@/components/AppDrawer/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import SoftBanner from "@/components/SoftBanner/index.vue";
import type {
  DanglingRefGroup,
  DiscrepancyItem,
  GhostDuplicateGroupItem,
  GhostDuplicateIgnore,
  GhostDuplicateTxn,
  SettleClearedHistoryItem,
  ShareIntegrityItem
} from "@/api/reconciliation";
import type { ReconciliationItem } from "@/api/eaccount";
import { provideNestedDialog } from "../composables/useNestedDialog";
import { domainTabs, type WorkbenchDomainKey } from "../constants/domainTabs";
import type { DanglingStage } from "../utils/danglingRefEnrichScope";
import {
  DETAIL_ERROR_KEY,
  detailLoadingOf,
  type ReconDetailContext
} from "../utils/reconDetail";
import { hasReconActionPanel, reconTrailQuery } from "../utils/reconDrawer";
import { stageBucketsOf } from "../utils/reconDetailView";
import type { ReconQueueItem } from "../utils/reconQueue";
import type { DividendActionEmit } from "../utils/dividendAction";
import ReconDetailHeader from "./ReconDetailHeader.vue";
import ReconContextPanel from "./ReconContextPanel.vue";
import ReconItemAction from "./ReconItemAction.vue";
import ReconInvestmentTrail from "./ReconInvestmentTrail.vue";
import ReconStagePanel from "./ReconStagePanel.vue";
import DomainBDiscTable from "./DomainBDiscTable.vue";
import EAccountDomainPanel from "./EAccountDomainPanel.vue";
import DomainDGhostTable from "./DomainDGhostTable.vue";
import DomainEDividendTaxTable from "./DomainEDividendTaxTable.vue";
import DomainGOrphanLedger from "./DomainGOrphanLedger.vue";
import UnownedReattachDialog from "./UnownedReattachDialog.vue";

defineOptions({ name: "ReconQueueDetail" });

/** 抽屉内弹窗打开时关掉自己的遮罩、内容退到背景，避免两层 modal 叠加。 */
const nestedDialogOpen = provideNestedDialog();

const props = defineProps<{
  item: ReconQueueItem | null;
  open: boolean;
  /** domain 与 item 解耦：?domain= 直达时无待办也要能看到空态处理区 */
  domain: WorkbenchDomainKey | null;
  /** 域 F 的当前阶段（漏斗，2026-11-13）：非空 = 单阶段面板，null = 全量形态 */
  activeStage: DanglingStage | null;
  ctx: ReconDetailContext;
}>();

const emit = defineEmits<{
  close: [];
  refresh: [key: string];
  supplement: [row: DiscrepancyItem];
  recompute: [row: DiscrepancyItem];
  ignore: [row: DiscrepancyItem, permanent?: boolean];
  fixDangling: [group: DanglingRefGroup];
  eaccountCover: [row: ReconciliationItem];
  eaccountIgnore: [row: ReconciliationItem];
  ghostIgnore: [group: GhostDuplicateGroupItem];
  ghostUndoIgnore: [item: GhostDuplicateIgnore];
  ghostDeleteTxn: [txn: GhostDuplicateTxn];
  dividendAction: DividendActionEmit;
  goTo: [to: string | { name: string }];
  fixOrphan: [item: ReconQueueItem];
  clearShare: [row: ShareIntegrityItem];
  settleUndo: [item: SettleClearedHistoryItem];
}>();

const detailDomain = computed(
  () => props.domain ?? props.item?.sourceDomain ?? null
);

/* 域 F 阶段漏斗：面板聚焦单组时上抛合成队列项（focusItem），头部/轨迹/来龙去脉随之切组级视角；返回阶段列表时面板发 null 退回。 */
const focusItem = ref<ReconQueueItem | null>(null);
const stagePanelRef = ref<{ clearFocus: () => void } | null>(null);
/** 展示主体：面板聚焦的单组合成项优先于外部选中的队列项 */
const drawerItem = computed(() => focusItem.value ?? props.item);
const stageBuckets = computed(() => stageBucketsOf(props.ctx.danglingRefs));

/** 换阶段 / 关抽屉时清掉聚焦合成项，避免残留旧组视角 */
watch([() => props.domain, () => props.activeStage], () => {
  focusItem.value = null;
});

/** 份额已清仓项没有可点动作：整块处理区不渲染，避免空卡片占位 */
const showItemAction = computed(
  () => !drawerItem.value || hasReconActionPanel(drawerItem.value)
);

/** 补建已清仓持仓历史项（#3962）：不是域 F 待办，不渲染阶段面板，但要保留底部撤销栏 */
const isSettleCleared = computed(
  () => drawerItem.value?.payload.kind === "settleCleared"
);

/** 底部固定操作栏：非 F 域的单条动作直接消费；F 域只给聚焦组消费 */
const footerItem = computed(() => {
  if (!drawerItem.value || !showItemAction.value) return null;
  if (detailDomain.value === "F" && !focusItem.value && !isSettleCleared.value)
    return null;
  return drawerItem.value;
});
const showFooter = computed(() => Boolean(focusItem.value || footerItem.value));

/** 核对并挂回：弹窗归抽屉持有，底部执行区事件递进来 */
const reattachVisible = ref(false);
const reattachGroup = ref<DanglingRefGroup | null>(null);
function openReattach(group: DanglingRefGroup): void {
  reattachGroup.value = group;
  reattachVisible.value = true;
}

function backToStage(): void {
  if (stagePanelRef.value) stagePanelRef.value.clearFocus();
  else focusItem.value = null;
}

/** 投资轨迹的取数键：判据在 utils/reconDrawer（纯函数 + 单测），组件只消费 */
const trail = computed(() =>
  drawerItem.value?.payload ? reconTrailQuery(drawerItem.value.payload) : null
);

function onVisibility(value: boolean): void {
  if (!value) emit("close");
}

const entry = domainTabs.find(t => t.key === "C")?.entry ?? null;
const errorKey = computed(() =>
  detailDomain.value ? (DETAIL_ERROR_KEY[detailDomain.value] ?? "all") : "all"
);
const detailError = computed(() => props.ctx.errors[errorKey.value] ?? "");

/** 遮罩判据在 `utils/reconDetail.detailLoadingOf`（纯函数 + 单测） */
const detailLoading = computed(() =>
  detailLoadingOf(
    props.ctx,
    detailDomain.value,
    errorKey.value,
    Boolean(drawerItem.value)
  )
);
</script>

<style scoped>
.domain-entry__text {
  min-width: 0;
}

.recon-detail__body {
  min-height: 0;
}

.recon-detail__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.recon-detail__footer {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.recon-detail__footer-back {
  display: flex;
}

.recon-detail__back-icon {
  margin-right: 4px;
}

.domain-entry {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-compact);
  margin-bottom: var(--space-3);
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.domain-entry__title {
  margin: 0 0 2px;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.domain-entry__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.domain-entry__actions {
  display: flex;
  flex-shrink: 0;
  gap: var(--space-2);
}
</style>
