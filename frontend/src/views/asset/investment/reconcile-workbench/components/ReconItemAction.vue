<template>
  <!-- 抽屉底部固定栏「处理动作」聚焦版：只给这一条一个明确动作；差异/E账户/重复/孤儿的弹窗在
       index.vue 收口（这里 emit），补记红利税/补全信息弹窗自包含就地打开。 -->
  <div class="recon-item-action">
    <!-- 补建已清仓持仓（#3962）：从首屏卡片折进「已处理」段后的抽屉动作区 -->
    <SettleClearedAction
      v-if="settleRow"
      :row="settleRow"
      @settle-undo="emit('settleUndo', $event)"
    />
    <p v-else-if="isDone" class="recon-item-action__done">{{ doneText }}</p>

    <!-- 域 E：补记红利税（自包含弹窗，已抽 TaxItemActionPanel，守 400 行体量门禁） -->
    <TaxItemActionPanel
      v-else-if="tax"
      :item="item"
      :tax-row="taxRow"
      @refresh="emit('refresh', 'tax')"
    />

    <!-- 域 F 执行区（漏斗 2026-11-13）：按 payload.stage 给唯一主动作 + 删除。
         错挂组不给「删除」（后端删除端点只认悬空流水，点了必 400）；
         无归属组（#3126）判据在 decideDanglingAction，没主动作时写原因。 -->
    <template v-else-if="danglingPayload">
      <p v-if="action.unowned" class="recon-item-action__reason">
        {{ action.unowned.reason }}
      </p>
      <div class="recon-item-action__buttons">
        <DanglingRefSettleClearedButton
          v-if="settleTarget"
          :group="settleTarget"
          @settled="emit('refresh', 'dangling')"
        />
        <el-button
          v-else-if="action.primaryLabel"
          type="primary"
          plain
          @click="runPrimary"
        >
          {{ action.primaryLabel }}
        </el-button>
        <el-button
          v-if="!stageIsMislink"
          type="danger"
          plain
          @click="openRemediation('delete')"
        >
          删除
        </el-button>
      </div>
      <DanglingRefRemediationDialog
        v-model="remediationVisible"
        :group="stageGroup"
        :mode="remediationMode"
        @submitted="emit('refresh', 'dangling')"
      />
      <DanglingRefRebuildDialog
        v-if="action.rebuildTarget"
        v-model="rebuildVisible"
        :group="stageGroup"
        @rebuilt="emit('refresh', 'rebuilt')"
      />
      <DanglingRefMislinkDialog
        v-if="stageIsMislink"
        v-model="mislinkVisible"
        :group="stageGroup"
        @fixed="emit('refresh', 'dangling')"
      />
    </template>

    <!-- 其余域：明确的一条动作 -->
    <template v-else>
      <div v-if="actions.length || discRow" class="recon-item-action__buttons">
        <el-button
          v-for="(btn, i) in actions"
          :key="i"
          :type="i === 0 ? 'primary' : 'default'"
          :plain="i === 0"
          @click="btn.run"
        >
          {{ btn.label }}
        </el-button>
        <ReconIgnoreAction v-if="discRow" @ignore="ignoreDisc" />
      </div>
      <p
        v-else-if="item.state === 'incomplete'"
        class="recon-item-action__hint"
      >
        系统按账户名找不到唯一对应的账本，不会替你猜。先核对账户名与账本名一致，再回来归账。
      </p>
      <!-- 一行动作解释：三个动作改的是不同的一侧（补流水 / 改持仓 / 写基准），
           不写清楚时用户只能靠点一次看结果来分辨，而写库是不可逆的 -->
      <p v-if="discAction" class="recon-item-action__hint">
        {{ DISC_ACTION_HINTS[discAction] }}
      </p>
      <p v-if="eaccountRisk" class="recon-item-action__risk">
        {{ eaccountRisk }}
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type {
  DiscrepancyItem,
  DividendEvidenceItem,
  DividendTaxPendingItem,
  DanglingRefGroup,
  GhostDuplicateGroupItem,
  GhostDuplicateIgnore,
  SettleClearedHistoryItem,
  ShareIntegrityItem
} from "@/api/reconciliation";
import type { ReconciliationItem } from "@/api/eaccount";
import type { DanglingStagePayload, ReconQueueItem } from "../utils/reconQueue";
import {
  DISC_ACTION_HINTS,
  DISC_ACTION_LABELS,
  discActionEvent,
  discActionOf
} from "../utils/discAction";
import { decideDanglingAction } from "../utils/danglingRefEnrichScope";
import {
  dividendActionLabel,
  dividendActionsOf,
  type DividendActionKey
} from "../utils/dividendAction";
import { runUnownedPrimary } from "../composables/useUnownedReattach";
import { ACTION_RISK_HINTS } from "../utils/reconLabels";
import TaxItemActionPanel from "./TaxItemActionPanel.vue";
import DanglingRefRemediationDialog from "./DanglingRefRemediationDialog.vue";
import DanglingRefRebuildDialog from "./DanglingRefRebuildDialog.vue";
import DanglingRefMislinkDialog from "./DanglingRefMislinkDialog.vue";
import DanglingRefSettleClearedButton from "./DanglingRefSettleClearedButton.vue";
import SettleClearedAction from "./SettleClearedAction.vue";
import ReconIgnoreAction from "./ReconIgnoreAction.vue";

defineOptions({ name: "ReconItemAction" });

const props = defineProps<{ item: ReconQueueItem }>();

const emit = defineEmits<{
  supplement: [row: DiscrepancyItem];
  recompute: [row: DiscrepancyItem];
  /** #3932：忽略分本期 / 以后都不提醒两种语义，第二个参数即是否永久 */
  ignore: [row: DiscrepancyItem, permanent?: boolean];
  fixDangling: [group: DanglingRefGroup];
  eaccountCover: [row: ReconciliationItem];
  eaccountIgnore: [row: ReconciliationItem];
  ghostIgnore: [group: GhostDuplicateGroupItem];
  ghostUndoIgnore: [item: GhostDuplicateIgnore];
  /** 分红证据缺口：动作 key + 原始行，判据在 utils/dividendAction.ts */
  dividendAction: [key: DividendActionKey, row: DividendEvidenceItem];
  goTo: [to: string | { name: string }];
  fixOrphan: [item: ReconQueueItem];
  /** 份额被流水反证：按账单清仓（流水已在抽屉轨迹里，不另开抽屉；判据在后端） */
  clearShare: [row: ShareIntegrityItem];
  /** 无归属组的「核对并挂回」：弹窗归抽屉底部固定栏持有 */
  reattach: [group: DanglingRefGroup];
  /** 撤销一次「补建已清仓持仓」（#3962） */
  settleUndo: [item: SettleClearedHistoryItem];
  refresh: [key: string];
}>();

const kind = computed(() => props.item.payload.kind);
const isDone = computed(() => props.item.state === "done");
const doneText = computed(() => {
  if (kind.value === "ghostIgnored")
    return "这组重复交易已经忽略，可在下方撤销。";
  return "这条待办已经处理过了。";
});

/** 补建已清仓持仓历史项（#3962）：done 态但需保留撤销 / 去账本入口 */
const settleRow = computed<SettleClearedHistoryItem | null>(() =>
  kind.value === "settleCleared"
    ? (props.item.payload as { row: SettleClearedHistoryItem }).row
    : null
);

const tax = computed(() => kind.value === "tax");
const taxRow = computed(
  () => (props.item.payload as { row: DividendTaxPendingItem }).row
);
/** 域 F 阶段载荷：阶段已在 payload.stage，组件不再重算判据 */
const danglingPayload = computed(() =>
  kind.value === "danglingStage"
    ? (props.item.payload as DanglingStagePayload)
    : null
);
const stageGroup = computed(() => danglingPayload.value?.groups[0] ?? null);
const stageIsMislink = computed(
  () => danglingPayload.value?.stage === "mislink"
);
const remediationVisible = ref(false);
const remediationMode = ref<"enrich" | "delete">("enrich");
const rebuildVisible = ref(false);
const mislinkVisible = ref(false);
/** 执行区决策（判据在 `danglingRefEnrichScope.decideDanglingAction`）：主动作文字 + 重建接线 */
const action = computed(() =>
  decideDanglingAction(
    danglingPayload.value?.stage,
    stageGroup.value,
    props.item.actionLabel
  )
);
/** 净额 ≤ 0 的无归属组：主动作是自包含的「建清仓持仓并挂回」，不走 runPrimary */
const settleTarget = computed(() =>
  action.value.unowned?.outcome === "settle" ? stageGroup.value : null
);
function openRemediation(mode: "enrich" | "delete"): void {
  remediationMode.value = mode;
  remediationVisible.value = true;
}

/** 主按钮按阶段分发：reattach/rebuild/fill/mislink 各走自己的弹窗或事件 */
function runPrimary(): void {
  const payload = danglingPayload.value;
  if (!payload) return;
  if (payload.stage === "unowned")
    return runUnownedPrimary(action.value, payload.groups[0]!, {
      onFill: () => openRemediation("enrich"),
      onRebuild: () => {
        rebuildVisible.value = true;
      },
      onReattach: group => emit("reattach", group)
    });
  if (payload.stage === "reattach") {
    emit("fixDangling", payload.groups[0]!);
    return;
  }
  if (payload.stage === "rebuild") {
    rebuildVisible.value = true;
    return;
  }
  if (payload.stage === "mislink") {
    mislinkVisible.value = true;
    return;
  }
  openRemediation("enrich");
}

/** 单条差异行（判据与文案都要它；只在 discrepancy 类待办上非空） */
const discRow = computed<DiscrepancyItem | null>(() =>
  kind.value === "discrepancy"
    ? (props.item.payload as { row: DiscrepancyItem }).row
    : null
);
/** #3932：把「是否永久」透传给父级；行由这里持有，组件不碰写路径 */
function ignoreDisc(permanent: boolean): void {
  if (discRow.value) emit("ignore", discRow.value, permanent);
}

const discAction = computed(() =>
  discRow.value ? discActionOf(discRow.value) : null
);

/** E账户归因的风险句（临门一脚）：只在抽屉按钮旁露一次，列表态不出现 */
const eaccountRisk = computed(() =>
  kind.value === "eaccount" ? ACTION_RISK_HINTS.eaccountCover : ""
);

/** 除税/缺信息两类自包含弹窗外，其余域给出这一条应做的动作；用 emit 复用 index.vue 收口的弹窗，不新增写路径。 */
const actions = computed(() => {
  const item = props.item;
  switch (kind.value) {
    case "discrepancy": {
      // 文案与事件按差异类型选（判据在 utils/discAction.ts）：原硬编码「补充这笔」，而 quantity 差异补录后差额不变（#3134），点多少次都平不了账。
      const row = discRow.value;
      const action = discAction.value;
      if (!row || !action) return [];
      return [
        {
          label: DISC_ACTION_LABELS[action],
          run: () => {
            if (discActionEvent(action) === "recompute") emit("recompute", row);
            else emit("supplement", row);
          }
        }
        // #3932：「忽略」不在这里作为普通按钮——它有本期/永久两种语义，
        // 统一交给 ReconIgnoreAction（下拉 + 永久二次确认），见下方模板
      ];
    }
    case "eaccount":
      return [
        {
          label: "核对并归因",
          run: () =>
            emit(
              "eaccountCover",
              (item.payload as { row: ReconciliationItem }).row
            )
        },
        {
          label: "忽略",
          run: () =>
            emit(
              "eaccountIgnore",
              (item.payload as { row: ReconciliationItem }).row
            )
        }
      ];
    case "ghost":
      return [
        {
          label: "忽略这组重复",
          run: () =>
            emit(
              "ghostIgnore",
              (item.payload as { row: GhostDuplicateGroupItem }).row
            )
        }
      ];
    case "ghostIgnored":
      return [
        {
          label: "撤销忽略",
          run: () =>
            emit(
              "ghostUndoIgnore",
              (item.payload as { row: GhostDuplicateIgnore }).row
            )
        }
      ];
    case "dividend": {
      const row = (item.payload as { row: DividendEvidenceItem }).row;
      return dividendActionsOf(row, !!item.undoable).map(key => ({
        label: dividendActionLabel(row, key),
        run: () => emit("dividendAction", key, row)
      }));
    }
    case "share": {
      const row = (item.payload as { row: ShareIntegrityItem }).row;
      // 流水已在抽屉「投资轨迹」里，不需要再开一个抽屉；oversold_cleared 已清仓，
      // 只有其余两态才可能「账单确认已没有这只」，给清仓入口。
      return row.flow_state === "oversold_cleared"
        ? []
        : [{ label: "按账单清仓", run: () => emit("clearShare", row) }];
    }
    case "orphan":
      return item.state === "ready"
        ? [{ label: "确认归入账本", run: () => emit("fixOrphan", item) }]
        : [];
    default:
      return [];
  }
});
</script>

<style scoped>
.recon-item-action {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.recon-item-action__reason {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-item-action__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  justify-content: flex-end;
}

.recon-item-action__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-item-action__risk {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--color-warning-ink);
}

.recon-item-action__done {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
}
</style>
