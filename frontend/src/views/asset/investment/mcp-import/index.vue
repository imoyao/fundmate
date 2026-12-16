<!--
  同步流水导入页（#3328）：从「对账页」带参数进来，三步走完。

  ## 与 /inventory/investment/import 的区别

  那条通道吃**文件**（上传 → 解析 → 预览 → 导入），预览行有编辑态、合并行、补价
  草稿；这条吃**上游流水接口**，行是后端算好的（`McpFlowRow`，带 `import_hash` /
  `is_duplicate` / `error`），提交走 `/flows/commit/`。两套行结构与提交通道都不同，
  硬塞进同一个 wizard 只会让核心导入链路多一个分支，所以这里自建三步；
  **共用**步骤条（ImportSteps）与展示壳（ImportFlowCard / ImportFlowColumns），
  预览表是同构重写（行结构与提交通道不同），不是把文件导入整条链路复制一遍。

  ## 为什么第一步不再问账户与账本

  它们从对账页带过来了（`provider / group / account / ledger`）。用户在对账页刚
  确认过「上游账户 → 哪个账本」，到这里再选一遍就是纯负担 —— 这正是本卡要消灭的。
-->
<template>
  <div class="flow-page">
    <header class="flow-head">
      <div class="flow-head__text">
        <h1 class="flow-head__title">同步流水</h1>
        <p class="flow-head__sub">
          <template v-if="entry">
            <span class="flow-head__key">上游账户</span>
            <strong class="flow-head__val">{{ accountLabel }}</strong>
            <IconifyIconOffline icon="ep:right" class="flow-head__arrow" />
            <span class="flow-head__key">同步到</span>
            <strong class="flow-head__val">{{ targetLabel }}</strong>
          </template>
          <template v-else>{{ subtitle }}</template>
        </p>
      </div>
      <div class="flow-head__actions">
        <el-button @click="backToReconcile">回到对账</el-button>
      </div>
    </header>

    <ImportSteps :steps="steps" :current="step" class="flow-page__steps" />

    <SoftBanner v-if="!target" variant="warning" icon="ep:warning">
      这个地址缺少参数（连接 / 上游账户 / 账本），所以不知道该往哪个账本导。
      <template #actions>
        <el-button @click="backToConnections">回到连接页</el-button>
      </template>
    </SoftBanner>

    <template v-else>
      <SoftBanner v-if="errorText" variant="danger" icon="ep:circle-close">
        {{ errorText }}
        <template #actions>
          <el-button @click="backToConnections"> 去重新授权 </el-button>
        </template>
      </SoftBanner>

      <ScopeStep
        v-if="step === 0"
        :mode="mode"
        :range="range"
        :loading="loading"
        :preview-done="previewTaskDone"
        :preview-total="previewTaskTotal"
        :policy="policy"
        :policy-loading="policyLoading"
        :policy-error="policyError"
        @update:mode="setMode"
        @update:range="setRange"
        @load="load"
        @retry-policy="loadPolicy"
      />

      <PreviewStep
        v-else-if="step === 1 && preview"
        :counts="preview.counts"
        :ledger-name="preview.ledger.name"
        :page-rows="pageRows"
        :checked="checked"
        :page="page"
        :page-count="pageCount"
        :visible-total="visibleTotal"
        :checked-count="checkedRows.length"
        :committing="committing"
        :view-filter="viewFilter"
        :refreshing-key="refreshingKey"
        :refreshed-key="refreshedKey"
        @toggle="toggleRow"
        @toggle-page="togglePage"
        @update:page="setPage"
        @update:view-filter="setViewFilter"
        @back="backToScope"
        @commit="commit"
        @refresh-detail="refreshDetail"
      />

      <ResultStep
        v-else-if="step === 2 && result"
        :result="result"
        @restart="restart"
        @back-to-reconcile="backToReconcile"
        @open-ledger="openLedger"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import SoftBanner from "@/components/SoftBanner/index.vue";
import ImportSteps from "@/views/asset/investment/import/components/ImportSteps.vue";
import { parseReconcileEntry, entryToQuery } from "../mcpSyncEntry";
import { defaultFlowRange } from "./flowRange";
import { ledgerLabel } from "./ledgerLabel";
import { useFlowImport, type FlowMode } from "./composables/useFlowImport";
import ScopeStep from "./components/ScopeStep.vue";
import PreviewStep from "./components/PreviewStep.vue";
import ResultStep from "./components/ResultStep.vue";

defineOptions({ name: "McpImport" });

const route = useRoute();
const router = useRouter();

const steps = [{ title: "选范围" }, { title: "预览勾选" }, { title: "结果" }];

/** 入口参数：与对账页同一份解析（缺参返回 null，页面给兜底） */
const entry = computed(() =>
  parseReconcileEntry(route.query as Record<string, unknown>)
);

const target = computed(() => entry.value);

const {
  step,
  mode,
  range,
  loading,
  committing,
  preview,
  previewDone: previewTaskDone,
  previewTotal: previewTaskTotal,
  policy,
  policyLoading,
  policyError,
  loadPolicy,
  checked,
  page,
  viewFilter,
  pageRows,
  pageCount,
  visibleTotal,
  checkedRows,
  result,
  errorText,
  load,
  refreshDetail,
  refreshingKey,
  refreshedKey,
  stopPolling,
  commit,
  restart,
  toggleRow,
  togglePage,
  setViewFilter
} = useFlowImport(() => target.value);

// 离开页面时停止轮询（后端任务继续，不丢结果），避免组件卸载后定时器空转。
onUnmounted(stopPolling);

range.value = defaultFlowRange();

// 用方法而不是模板内联赋值：解构出来的 ref 在模板里会被自动解包，
// 但「给它赋值」是否回写到 ref 取决于编译器的 MAYBE_REF 处理，写方法最稳。
function setMode(value: FlowMode): void {
  mode.value = value;
}

function setRange(value: [string, string] | null): void {
  range.value = value;
}

function setPage(value: number): void {
  page.value = value;
}

/** 拆成两段：页头给一句话，步骤卡里分两行展示（用户不必在长句里找落点） */
const accountLabel = computed(() =>
  entry.value ? entry.value.accountName || entry.value.account.id : "—"
);
const targetLabel = computed(() =>
  entry.value
    ? ledgerLabel(policy.value?.ledger.name, entry.value.ledgerId)
    : "—"
);
const subtitle = computed(() => {
  if (!entry.value) return "缺少入口参数";
  return `上游账户「${accountLabel.value}」→ ${targetLabel.value}`;
});

/** 回上一步：重选范围（预览数据保留，再拉一次会覆盖） */
function backToScope(): void {
  step.value = 0;
}

function backToConnections(): void {
  void router.push("/settings/mcp-connections");
}

/** 回对账页：带同一组参数，落地即自动重跑对账 */
function backToReconcile(): void {
  if (!entry.value) {
    backToConnections();
    return;
  }
  void router.push({
    path: "/investment/mcp-reconcile",
    query: entryToQuery(entry.value)
  });
}

function openLedger(): void {
  if (!entry.value) return;
  void router.push({
    name: "LedgerDetail",
    params: { id: String(entry.value.ledgerId) }
  });
}
</script>

<style scoped>
.flow-page {
  padding: var(--space-4) var(--space-5) var(--space-6);
}

.flow-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}

.flow-head__title {
  margin: 0;
  font-size: var(--text-title);
  font-weight: 600;
  color: var(--text-primary);
}

.flow-head__sub {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  align-items: center;
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
}

/* 账户与账本是这一页唯一的上下文，弱化成二级文字就等于让用户自己去猜 */
.flow-head__key {
  color: var(--text-tertiary-ink);
}

.flow-head__val {
  font-weight: 600;
  color: var(--text-primary);
}

.flow-head__arrow {
  margin: 0 var(--space-1);

  /* 箭头是标点不是内容：相对缩小走 %（85% == 0.85em，视觉等价），
     em 是 R2 守卫的基线口子、% 是本仓惯用法，见 ImportSteps 同款处理 */
  font-size: 85%;
  color: var(--text-disabled);
}

.flow-page__steps {
  margin-bottom: var(--space-4);
}
</style>
