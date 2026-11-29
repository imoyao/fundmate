<!--
  数据同步向导（#3304/#3315）：账户类型 → 账户 → 落点账本 → 拉取 → 置信度判定。

  三段级联全部单选（交互按「导入」惯例）；工具名由后端按组推导，前端不出现。
  账户清单与绑定状态都由后端下发，前端不维护映射。结果页在 SyncResultPanel。
  铁律不变：不信任用户的单次选择，低置信默认不导入，「仍要导入」必须二次确认。
-->
<template>
  <el-dialog
    :model-value="visible"
    title="同步数据"
    width="600px"
    @update:model-value="onVisibleChange"
  >
    <template v-if="step === 'select'">
      <div v-loading="loading" class="sync-steps">
        <section class="sync-section">
          <h4 class="sync-section__title">1. 选择账户类型</h4>
          <el-radio-group v-model="selectedGroup" class="sync-types">
            <el-radio
              v-for="group in groups"
              :key="group.group"
              :value="group.group"
              :disabled="!group.accounts.length"
              class="sync-type"
            >
              <span class="sync-type__name">{{ group.label }}</span>
              <span class="sync-type__count">
                {{
                  group.accounts.length
                    ? `${group.accounts.length} 个账户`
                    : "（无账户）"
                }}
              </span>
            </el-radio>
          </el-radio-group>
        </section>

        <section class="sync-section" :class="{ 'is-idle': !selectedGroup }">
          <h4 class="sync-section__title">2. 选择账户</h4>
          <p v-if="!selectedGroup" class="sync-section__hint">
            先在上面选择账户类型
          </p>
          <el-radio-group
            v-else
            v-model="selectedAccount"
            class="sync-accounts"
          >
            <el-radio
              v-for="account in selectedGroupData?.accounts ?? []"
              :key="account.id"
              :value="account.id"
              class="sync-account"
            >
              <span class="sync-account__name">
                {{ account.name || account.id }}
              </span>
              <span v-if="account.lastSyncTime" class="sync-account__synced">
                上游同步于 {{ account.lastSyncTime }}
              </span>
              <span
                v-if="account.link?.ledger_name"
                class="sync-account__linked"
              >
                已绑定 {{ account.link.ledger_name }}
              </span>
              <el-button
                v-if="account.link"
                link
                type="danger"
                size="small"
                class="sync-account__unbind"
                @click.prevent="unbind(account.id)"
              >
                解绑
              </el-button>
            </el-radio>
          </el-radio-group>
        </section>

        <section class="sync-section" :class="{ 'is-idle': !selectedAccount }">
          <h4 class="sync-section__title">3. 同步到哪个账本</h4>
          <p v-if="!selectedAccount" class="sync-section__hint">
            先在上面选择账户
          </p>
          <el-radio-group
            v-else
            v-model="selectedLedger"
            v-loading="ledgersLoading"
          >
            <el-radio
              v-for="ledger in ledgers"
              :key="ledger.id"
              :value="ledger.id"
            >
              <span class="sync-type__name">{{ ledger.name }}</span>
              <span
                v-if="boundLedgerId && selectedLedger === boundLedgerId"
                class="sync-account__linked"
              >
                上次绑定
              </span>
            </el-radio>
          </el-radio-group>
        </section>
      </div>

      <div class="sync-footer">
        <el-button @click="close">取消</el-button>
        <el-button
          type="primary"
          :disabled="!selectedAccount || !selectedLedger"
          :loading="syncing"
          @click="startSync"
        >
          {{ syncing ? "正在取数（约 10~40 秒）…" : "开始对账" }}
        </el-button>
      </div>
    </template>

    <template v-else-if="result">
      <SyncResultPanel
        :result="result"
        @retry="backToSelect"
        @done="close"
        @flow="goFlows"
      />
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { getLedgers } from "@/api/ledger";
import SyncResultPanel from "./SyncResultPanel.vue";
import {
  fetchMcpAccounts,
  unbindMcpLink,
  type McpAccountEntry,
  type McpAccountGroup,
  type McpReconcileResult
} from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { isMcpAuthError } from "../mcpServices";
import type { FlowTarget } from "../mcpFlowTypes";
import { SyncTaskError, useMcpSyncTask } from "../useMcpSyncTask";

defineOptions({ name: "McpSyncDialog" });

const props = defineProps<{
  visible: boolean;
  provider: string;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  /** 对账完成（**不写账本**）：父层只做一次提示，没有数据要刷新 */
  reconciled: [provider: string];
  /** McpAuthError：父层把该卡片翻到「重新授权」态（#3303） */
  "auth-error": [provider: string];
  /** 从对账结果去写库（#3326）：带上已选账户与落点，父层打开流水对话框 */
  "flow-request": [target: FlowTarget];
}>();

const step = ref<"select" | "result">("select");
const loading = ref(false);
const syncing = ref(false);
const groups = ref<McpAccountGroup[]>([]);
const selectedGroup = ref<string>("");
const selectedAccount = ref<string>("");
const ledgers = ref<{ id: number; name: string }[]>([]);
const ledgersLoading = ref(false);
const selectedLedger = ref<number>(0);
const result = ref<McpReconcileResult | null>(null);
/** 异步同步：建任务 + 轮询（关窗即停；任务在后端继续跑）。
 *
 * 传**取值函数**而非 `props.provider`：本组件常驻挂载，setup 时 provider 还是
 * 空串，抄下来就永远是空串 —— 请求打到 `/connections//sync/`，后端回 405。
 */
const { run: runSyncTask, stop: stopSyncTask } = useMcpSyncTask(
  () => props.provider
);

/** 所选类型的组数据（含该组账户列表） */
const selectedGroupData = computed(() =>
  groups.value.find(group => group.group === selectedGroup.value)
);

/** 当前选中账户的绑定信息（null = 未绑定） */
const selectedAccountData = computed<McpAccountEntry | null>(() => {
  const accounts = selectedGroupData.value?.accounts ?? [];
  return accounts.find(account => account.id === selectedAccount.value) ?? null;
});

/** 已绑定过的落点（预选 + 「上次绑定」标记） */
const boundLedgerId = computed(
  () => selectedAccountData.value?.link?.ledger_id ?? null
);

/** 每次打开都重新拉账户清单：上游账户可能刚同步过，缓存不新鲜 */
watch(
  () => props.visible,
  visible => {
    if (!visible) {
      // 关窗即停止轮询：任务在后端继续跑完（绑定/审计照落），只是本页不再等
      stopSyncTask();
      return;
    }
    step.value = "select";
    result.value = null;
    selectedGroup.value = "";
    selectedAccount.value = "";
    selectedLedger.value = 0;
    void loadAccounts();
    void loadLedgers();
  }
);

/** 换账户类型后清空已选账户：跨类型的选中项会被后端拒绝 */
watch(selectedGroup, () => {
  selectedAccount.value = "";
});

/** 换账户后预选其绑定落点：绑定过就不用再选一遍 */
watch(
  selectedAccount,
  () => {
    selectedLedger.value = boundLedgerId.value ?? 0;
  },
  { immediate: true }
);

async function loadAccounts(): Promise<void> {
  loading.value = true;
  try {
    const response = await fetchMcpAccounts(props.provider);
    groups.value = response.data?.groups ?? [];
    // 只有一个类型有账户时（最常见：单券商单账户）直接预选，少一次点击
    const usable = groups.value.filter(group => group.accounts.length);
    if (usable.length === 1) {
      selectedGroup.value = usable[0].group;
      if (usable[0].accounts.length === 1) {
        selectedAccount.value = usable[0].accounts[0].id;
      }
    }
  } catch (error) {
    if (isMcpAuthError(error)) emit("auth-error", props.provider);
    ElMessage.error(errorMessageOf(error) || "账户清单获取失败，请稍后重试");
    close();
  } finally {
    loading.value = false;
  }
}

/** 落点候选：活跃账本（后端 list_ledgers 已过滤归档与聚合账户） */
async function loadLedgers(): Promise<void> {
  ledgersLoading.value = true;
  try {
    const response = await getLedgers();
    ledgers.value = (response.data ?? []).map(({ id, name }) => ({ id, name }));
  } catch {
    ElMessage.error("账本清单获取失败，请稍后重试");
  } finally {
    ledgersLoading.value = false;
  }
}

/** 解除绑定后刷新账户清单（link 字段要跟着变） */
async function unbind(accountId: string): Promise<void> {
  const group = selectedGroup.value;
  if (!group) return;
  try {
    await unbindMcpLink(props.provider, group, accountId);
    await loadAccounts();
    selectedLedger.value = 0;
  } catch {
    ElMessage.error("解绑失败，请稍后重试");
  }
}

function onVisibleChange(value: boolean): void {
  if (!value) close();
}

function close(): void {
  emit("update:visible", false);
}

async function startSync(): Promise<void> {
  if (!selectedGroup.value || !selectedAccount.value || !selectedLedger.value)
    return;
  syncing.value = true;
  try {
    // 异步链路：建任务（202）→ 轮询到终态；上游那 10~40 秒不再卡着这个请求
    const data = await runSyncTask({
      accounts: [{ group: selectedGroup.value, id: selectedAccount.value }],
      ledger_id: selectedLedger.value
    });
    result.value = data;
    step.value = "result";
    emit("reconciled", props.provider);
  } catch (error) {
    // 主动关窗停止等待不算失败，不弹错
    if (error instanceof SyncTaskError && error.kind === "cancelled") return;
    if (isMcpAuthError(error)) emit("auth-error", props.provider);
    ElMessage.error(errorMessageOf(error) || "同步失败，请稍后重试");
  } finally {
    syncing.value = false;
  }
}

function backToSelect(): void {
  step.value = "select";
  result.value = null;
}

/** 去同步流水/建仓：把「我刚对完的那个账户 + 那个账本」原样带过去，
 *  否则用户要在新对话框里重选一遍，还容易选错。 */
function goFlows(): void {
  const data = result.value;
  if (!data || !data.ledger.id) return;
  emit("flow-request", {
    account: {
      group: data.account.group,
      id: data.account.id,
      name: selectedAccountData.value?.name
    },
    ledgerId: data.ledger.id
  });
  close();
}
</script>

<style scoped>
.sync-steps {
  min-height: 160px;
}

.sync-section {
  margin-bottom: var(--space-4);
}

/* 未选类型时第二段整体压暗，视觉上表达「先做第一步」的顺序 */
.sync-section.is-idle {
  opacity: 0.55;
}

.sync-section__title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

.sync-section__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-types,
.sync-accounts {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  align-items: stretch;
}

.sync-type,
.sync-account {
  height: auto;
  margin-right: 0;
}

.sync-account__synced,
.sync-type__count {
  margin-left: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.sync-account__linked {
  margin-left: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.sync-account__unbind {
  margin-left: var(--space-2);
}

.sync-footer {
  display: flex;
  gap: var(--space-2);
  justify-content: flex-end;
  margin-top: var(--space-4);
}
</style>
