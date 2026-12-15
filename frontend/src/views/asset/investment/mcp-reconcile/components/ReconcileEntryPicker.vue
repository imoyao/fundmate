<!--
  对账页缺入口参数时的选择态：服务 → 上游账户 → 本地账本。

  口径（2026-12-15 重设计）：
  - 对账不依赖事先绑定：上游账户可选任意本地账本比对；
  - 若该账户有默认账本则预选，改选其他账本时在按钮上方说明「对账后会更新默认」；
  - 下拉控件走通用件（McpAccountSelect / LedgerSelect），选项带账户组、名称、ID、
    默认账本胶囊与账本徽标。
-->
<template>
  <section class="recon-pick">
    <header class="recon-pick__head">
      <h2 class="recon-pick__title">选择对账账户</h2>
      <p class="recon-pick__hint">
        对账只做比对、不写入账本。选好上游账户与本地账本，即可查看持仓与成本的差异。
      </p>
    </header>

    <p v-if="connectionsLoading" class="recon-pick__status" role="status">
      正在读取已连接的服务…
    </p>
    <div v-else-if="connectionsError" class="recon-pick__error" role="alert">
      <span>{{ connectionsError }}</span>
      <el-button link type="primary" @click="loadConnections">重试</el-button>
    </div>
    <div v-else-if="!providers.length" class="recon-pick__empty">
      <p class="recon-pick__empty-title">还没有可对账的连接</p>
      <p class="recon-pick__hint">
        先连接支持同步的数据服务并完成授权，再回来对账。
      </p>
      <el-button @click="emit('go-connections')">去连接数据服务</el-button>
    </div>

    <template v-else>
      <div class="recon-pick__grid">
        <div v-if="providers.length > 1" class="recon-pick__field">
          <span class="recon-pick__label">服务</span>
          <el-select
            v-model="pickedProvider"
            class="recon-pick__select"
            aria-label="选择服务"
            placeholder="选择已连接的服务"
            popper-class="recon-pick-popper"
          >
            <el-option
              v-for="item in providers"
              :key="item.provider"
              :label="item.name"
              :value="item.provider"
            />
          </el-select>
        </div>
        <div v-else class="recon-pick__field">
          <span class="recon-pick__label">服务</span>
          <span class="recon-pick__static">{{ providers[0]?.name }}</span>
        </div>

        <div class="recon-pick__field">
          <span class="recon-pick__label">上游账户</span>
          <p v-if="!pickedProvider" class="recon-pick__status">
            先选择服务，再读取上游账户。
          </p>
          <p
            v-else-if="accountsLoading"
            class="recon-pick__status"
            role="status"
          >
            正在读取上游账户…
          </p>
          <div v-else-if="accountsError" class="recon-pick__error" role="alert">
            <span>{{ accountsError }}</span>
            <el-button link type="primary" @click="loadAccounts">
              重试
            </el-button>
          </div>
          <template v-else-if="accounts">
            <McpAccountSelect
              v-if="hasAccounts"
              v-model="pickedAccountKey"
              :groups="accounts"
            />
            <p v-else class="recon-pick__status">该服务下没有可用上游账户。</p>
          </template>
          <p v-else class="recon-pick__status">先选服务再读上游账户。</p>
        </div>

        <div class="recon-pick__field">
          <span class="recon-pick__label">本地账本</span>
          <p
            v-if="ledgersLoading && !ledgers.length"
            class="recon-pick__status"
            role="status"
          >
            正在读取本地账本…
          </p>
          <div
            v-else-if="ledgersError && !ledgers.length"
            class="recon-pick__error"
            role="alert"
          >
            <span>{{ ledgersError }}</span>
            <el-button link type="primary" @click="loadLedgers(true)">
              重试
            </el-button>
          </div>
          <template v-else>
            <LedgerSelect v-model="pickedLedgerId" :ledgers="ledgers" />
            <p
              v-if="!ledgers.length && !ledgersLoading"
              class="recon-pick__status"
            >
              还没有可选账本，请先到资产管理创建账户。
            </p>
          </template>
        </div>
      </div>

      <p v-if="ledgerHint" class="recon-pick__ledger-hint">
        {{ ledgerHint }}
      </p>

      <footer class="recon-pick__foot">
        <p class="recon-pick__note">对账只读，不会改写账本流水与持仓。</p>
        <el-button
          type="primary"
          size="large"
          :disabled="!pickedEntry"
          @click="start"
        >
          开始对账
        </el-button>
      </footer>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import LedgerSelect from "@/components/LedgerSelect/index.vue";
import McpAccountSelect from "@/views/mcp-connections/components/McpAccountSelect.vue";
import type { ReconcileEntry } from "../../mcpSyncEntry";
import { useReconcilePicker } from "../composables/useReconcilePicker";

defineOptions({ name: "McpReconcileEntryPicker" });

const props = withDefaults(
  defineProps<{
    /** 从连接卡片带过来的服务（provider）；为空则不预选 */
    initialProvider?: string;
  }>(),
  { initialProvider: "" }
);

const emit = defineEmits<{
  start: [entry: ReconcileEntry];
  "go-connections": [];
}>();

const {
  providers,
  connectionsLoading,
  connectionsError,
  pickedProvider,
  accounts,
  accountsLoading,
  accountsError,
  pickedAccountKey,
  pickedLedgerId,
  ledgers,
  ledgersLoading,
  ledgersError,
  pickedEntry,
  defaultLedgerOfPicked,
  willChangeDefault,
  loadConnections,
  loadAccounts,
  loadLedgers
} = useReconcilePicker(props.initialProvider);

const hasAccounts = computed(() =>
  (accounts.value ?? []).some(group => group.accounts.length > 0)
);

const pickedLedgerName = computed(() => {
  const id = pickedLedgerId.value;
  if (id == null) return "";
  return ledgers.value.find(item => item.id === id)?.name || `账本 #${id}`;
});

/** 选账本时的默认值说明：让「对账会更新默认账本」在提交前可见 */
const ledgerHint = computed(() => {
  if (!pickedAccountKey.value || pickedLedgerId.value == null) return "";
  const bound = defaultLedgerOfPicked.value;
  if (bound && willChangeDefault.value) {
    return `对账后，该账户的默认账本将更新为「${pickedLedgerName.value}」。`;
  }
  if (bound) return "已按默认账本预选；也可以改选其他账本。";
  return `对账后会把「${pickedLedgerName.value}」记为该账户的默认账本。`;
});

function start(): void {
  const entry = pickedEntry.value;
  if (!entry) return;
  emit("start", entry);
}
</script>

<style scoped lang="scss">
@use "@/style/breakpoints" as bp;

.recon-pick {
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-raised);
}

.recon-pick__head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin-bottom: var(--space-4);
}

.recon-pick__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
}

.recon-pick__hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.recon-pick__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--space-4);
}

.recon-pick__field {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.recon-pick__label {
  font-size: var(--text-label);
  font-weight: 500;
  line-height: 20px;
  color: var(--text-secondary);
}

.recon-pick__select {
  width: 100%;
}

/* 服务唯一时不做「只有一个选项的下拉」，以同高的只读胶囊呈现 */
.recon-pick__static {
  display: inline-flex;
  align-items: center;
  height: 32px;
  padding: 0 var(--space-3);
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
  white-space: nowrap;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.recon-pick__status,
.recon-pick__error {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-pick__error {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  color: var(--color-danger-ink);
}

.recon-pick__ledger-hint {
  padding: var(--space-2) var(--space-3);
  margin: var(--space-4) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-sm);
}

.recon-pick__empty {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: flex-start;
}

.recon-pick__empty-title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.recon-pick__foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding-top: var(--space-4);
  margin-top: var(--space-standard);
  border-top: 1px solid var(--border-subtle);
}

.recon-pick__note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .recon-pick__foot :deep(.el-button) {
    width: 100%;
  }
}
</style>

<!-- 服务下拉浮层被 teleport 到 body，按 popper-class 限定 -->
<style>
.recon-pick-popper.el-popper {
  border-color: var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-float);
}

.recon-pick-popper .el-select-dropdown__list {
  padding: 6px;
}

.recon-pick-popper .el-select-dropdown__item {
  height: auto;
  min-height: 36px;
  padding: 8px 10px;
  margin: 2px 0;
  font-size: var(--text-small);
  line-height: 20px;
  border-radius: var(--radius-sm);
}

.recon-pick-popper .el-select-dropdown__item.is-hovering,
.recon-pick-popper .el-select-dropdown__item:hover {
  background-color: var(--bg-hover);
}

.recon-pick-popper .el-select-dropdown__item.is-selected {
  font-weight: 500;
  color: var(--text-primary);
  background-color: var(--brand-100);
}
</style>
