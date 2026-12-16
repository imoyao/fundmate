<!--
  外部账户对账页（#3328）：把「对账」从 600px 弹窗搬出来。

  ## 为什么是独立页，而不是塞进「对账中心」

  对账中心（/investment/reconcile-workbench）是**七类待办的统一队列**，每一类都由
  后端定时算好、只读现成快照；而这里要**按账户实时拉上游**（10~35 秒、必须先有
  异步任务），两者数据来源与节奏都不同，塞进队列会让「待办数」这个口径失真。
  所以它是一条独立的隐藏路由，入口挂在连接卡片上（必须带参数，没有参数无从下手）。

  ## 只读契约

  本页**不写账本**（后端 `wrote=false`）。看完差异要写数据，走页脚的「去导入流水」，
  跳到导入页 —— 「诊断」与「写库」不放在同一个页面上，是这一轮重做的核心。
-->
<template>
  <div class="mcp-recon-page">
    <header class="mcp-recon-head">
      <div class="mcp-recon-head__text">
        <h1 class="mcp-recon-head__title">外部账户对账</h1>
        <p class="mcp-recon-head__sub">{{ subtitle }}</p>
      </div>
      <div class="mcp-recon-head__actions">
        <el-button @click="backToConnections">返回连接</el-button>
        <el-button v-if="entry" :loading="running" @click="runReconcile">
          重新对账
        </el-button>
        <el-button v-if="entry && result" type="primary" @click="goImport">
          {{
            result.ledger_state === "empty"
              ? "按期初建仓写入"
              : "去导入页补齐差异"
          }}
        </el-button>
      </div>
    </header>

    <ReconcileEntryPicker
      v-if="!entry"
      :initial-provider="initialProvider"
      @start="startWithEntry"
      @go-connections="backToConnections"
    />

    <SoftBanner v-else-if="errorText" variant="danger" icon="ep:circle-close">
      {{ errorText }}
      <template #actions>
        <el-button @click="runReconcile">重试</el-button>
        <el-button v-if="authFailed" @click="backToConnections">
          去重新授权
        </el-button>
      </template>
    </SoftBanner>

    <div v-if="running" class="mcp-recon-waiting" role="status">
      <IconifyIconOffline icon="ep:loading" class="mcp-recon-waiting__icon" />
      <div class="mcp-recon-waiting__text">
        <p class="mcp-recon-waiting__title">正在从上游拉取持仓</p>
        <p class="mcp-recon-waiting__desc">
          约需 10~35
          秒。可以离开这一页，任务在后端继续；回来点「重新对账」即可看到结果。
        </p>
      </div>
    </div>

    <template v-else-if="result">
      <ReconcileSummary :result="result" />
      <ReconcileGroup
        v-for="group in groups"
        :key="group.status"
        :group="group"
        :ledger-id="result.ledger.id"
      />
      <p v-if="!result.rows.length" class="mcp-recon-empty">
        两边都没有持仓（上游账户可能是空的，或账户类型选错了）。
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import type { McpReconcileResult } from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { SyncTaskError, useMcpSyncTask } from "./useMcpSyncTask";
import { isMcpAuthError } from "@/views/mcp-connections/mcpServices";
import {
  entryToQuery,
  parseReconcileEntry,
  type ReconcileEntry
} from "../mcpSyncEntry";
import { buildReconcileGroups } from "./reconcileGroups";
import ReconcileEntryPicker from "./components/ReconcileEntryPicker.vue";
import ReconcileSummary from "./components/ReconcileSummary.vue";
import ReconcileGroup from "./components/ReconcileGroup.vue";

defineOptions({ name: "McpReconcile" });

const route = useRoute();
const router = useRouter();

/** 入口参数全来自 URL：缺一项就 null，页面给兜底而不是拿空串去请求（空串会拼出 405） */
const entry = computed(() =>
  parseReconcileEntry(route.query as Record<string, unknown>)
);

/** 只带 provider 进入时（卡片「去对账」）的选择态预选服务 */
const initialProvider = computed(() => {
  const raw = route.query.provider;
  return typeof raw === "string" ? raw : "";
});

const { run, stop } = useMcpSyncTask(() => entry.value?.provider ?? "");

const running = ref(false);
const errorText = ref("");
const authFailed = ref(false);
const result = ref<McpReconcileResult | null>(null);

const groups = computed(() => buildReconcileGroups(result.value?.rows ?? []));

const subtitle = computed(() => {
  if (!entry.value) return "选择上游账户与本地账本，查看持仓差异";
  const account = entry.value.accountName || entry.value.account.id;
  const ledger = result.value?.ledger.name
    ? `「${result.value.ledger.name}」`
    : `#${entry.value.ledgerId}`;
  return `上游账户「${account}」→ 本地账本 ${ledger}`;
});

/** 选择器补齐入口参数：写回 URL（可收藏 / 可分享），watch 会接着跑对账 */
function startWithEntry(picked: ReconcileEntry): void {
  void router.replace({
    path: route.path,
    query: entryToQuery(picked)
  });
}

async function runReconcile(): Promise<void> {
  const target = entry.value;
  if (!target || running.value) return;
  running.value = true;
  errorText.value = "";
  authFailed.value = false;
  try {
    result.value = await run({
      accounts: [target.account],
      ledger_id: target.ledgerId
    });
  } catch (error) {
    // 离开页面导致的停止不是失败，不弹错
    if (error instanceof SyncTaskError && error.kind === "cancelled") return;
    result.value = null;
    authFailed.value = isMcpAuthError(error);
    errorText.value = authFailed.value
      ? "连接授权已失效，需要重新授权后再对账。"
      : errorMessageOf(error) || "对账失败，请稍后重试";
  } finally {
    running.value = false;
  }
}

function backToConnections(): void {
  void router.push("/settings/mcp-connections");
}

/** 去写库：把账户与账本原样带过去，不让用户在新页面重选一遍 */
function goImport(): void {
  if (!entry.value) return;
  void router.push({
    path: "/investment/mcp-import",
    query: entryToQuery(entry.value)
  });
}

onMounted(() => {
  void runReconcile();
});

// 同一个组件被复用换账户时（从连接页再点另一张卡）要重跑，否则看到的是上一个账户的结果
watch(
  () => [
    route.query.provider,
    route.query.group,
    route.query.account,
    route.query.ledger
  ],
  () => {
    result.value = null;
    errorText.value = "";
    void runReconcile();
  }
);

// 离开即停轮询：任务在后端继续，别让已卸载的组件继续打接口
onBeforeUnmount(() => stop());
</script>

<style scoped>
.mcp-recon-page {
  padding: var(--space-4) var(--space-5) var(--space-6);
}

.mcp-recon-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: var(--space-4);
}

.mcp-recon-head__title {
  margin: 0;
  font-size: var(--text-title);
  font-weight: 600;
  color: var(--text-primary);
}

.mcp-recon-head__sub {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
}

.mcp-recon-head__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.mcp-recon-waiting {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
  padding: var(--space-4) var(--space-5);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.mcp-recon-waiting__icon {
  flex-shrink: 0;
  margin-top: 2px;
  font-size: var(--text-num-strong);
  color: var(--brand-700);
  animation: mcp-recon-spin 1s linear infinite;
}

.mcp-recon-waiting__text {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.mcp-recon-waiting__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.5;
  color: var(--text-primary);
}

.mcp-recon-waiting__desc {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

@keyframes mcp-recon-spin {
  from {
    transform: rotate(0deg);
  }

  to {
    transform: rotate(360deg);
  }
}

.mcp-recon-empty {
  margin: var(--space-4) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
