<!--
  对账页缺入口参数时的选择态：服务 → 上游账户 → 本地账本。

  为什么不保留「缺少参数，回连接页」的死胡同：对账页是可收藏 / 可分享的地址，
  缺参时让用户自己回连接页再重新找入口，等于把「选哪个账户对哪个账本」这件事
  藏回上一层。这里就地给同一组选择，选完即补上 URL 参数并自动开始对账。
-->
<template>
  <section class="recon-pick">
    <div class="recon-pick__head">
      <h2 class="recon-pick__title">选择对账账户</h2>
      <p class="recon-pick__hint">
        选一个已连接的服务与上游账户，再选要比对的本地账本。
      </p>
    </div>

    <p v-if="connectionsLoading" class="recon-pick__status" role="status">
      正在读取已连接的服务…
    </p>
    <div v-else-if="connectionsError" class="recon-pick__error" role="alert">
      <span>{{ connectionsError }}</span>
      <el-button link type="primary" size="small" @click="loadConnections">
        重试
      </el-button>
    </div>
    <div v-else-if="!providers.length" class="recon-pick__empty">
      <p class="recon-pick__status">
        还没有支持对账的连接。先连接数据服务并完成授权，再回来对账。
      </p>
      <el-button size="small" @click="emit('go-connections')">
        去连接数据服务
      </el-button>
    </div>

    <template v-else>
      <div class="recon-pick__grid">
        <div class="recon-pick__field">
          <span class="recon-pick__label">服务</span>
          <el-select
            v-model="pickedProvider"
            class="recon-pick__select"
            aria-label="选择服务"
            placeholder="选择已连接的服务"
          >
            <el-option
              v-for="item in providers"
              :key="item.provider"
              :label="item.name"
              :value="item.provider"
            />
          </el-select>
        </div>

        <div class="recon-pick__field">
          <span class="recon-pick__label">上游账户</span>
          <p v-if="accountsLoading" class="recon-pick__status" role="status">
            正在读取上游账户…
          </p>
          <div v-else-if="accountsError" class="recon-pick__error" role="alert">
            <span>{{ accountsError }}</span>
            <el-button link type="primary" size="small" @click="loadAccounts">
              重试
            </el-button>
          </div>
          <el-select
            v-else-if="accounts"
            v-model="pickedAccountKey"
            class="recon-pick__select"
            filterable
            aria-label="选择上游账户"
            placeholder="选择上游账户"
          >
            <el-option-group
              v-for="group in accounts"
              :key="group.group"
              :label="group.label"
            >
              <el-option
                v-for="account in group.accounts"
                :key="accountKey(group.group, account.id)"
                :label="accountOptionLabel(group.group, account)"
                :value="accountKey(group.group, account.id)"
              />
            </el-option-group>
          </el-select>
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
            <el-button
              link
              type="primary"
              size="small"
              @click="loadLedgers(true)"
            >
              重试
            </el-button>
          </div>
          <el-select
            v-else
            v-model="pickedLedgerId"
            class="recon-pick__select"
            filterable
            aria-label="选择本地账本"
            placeholder="选择要比对的账本"
          >
            <el-option
              v-for="ledger in ledgers"
              :key="ledger.id"
              :label="ledger.name"
              :value="ledger.id"
            />
          </el-select>
        </div>
      </div>

      <footer class="recon-pick__foot">
        <el-button type="primary" :disabled="!pickedEntry" @click="start">
          开始对账
        </el-button>
        <p class="recon-pick__note">
          只比对持仓，不写入账本；差异大时可回连接页核对账本绑定。
        </p>
      </footer>
    </template>
  </section>
</template>

<script setup lang="ts">
import type { ReconcileEntry } from "../../mcpSyncEntry";
import { useReconcilePicker } from "../composables/useReconcilePicker";

defineOptions({ name: "McpReconcileEntryPicker" });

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
  loadConnections,
  loadAccounts,
  loadLedgers,
  accountOptionLabel,
  accountKey
} = useReconcilePicker();

function start(): void {
  const entry = pickedEntry.value;
  if (!entry) return;
  emit("start", entry);
}
</script>

<style scoped>
.recon-pick {
  padding: var(--space-4);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
}

.recon-pick__head {
  margin-bottom: var(--space-4);
}

.recon-pick__title {
  margin: 0;
  font-size: var(--text-heading);
  font-weight: 600;
  color: var(--text-primary);
}

.recon-pick__hint {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.recon-pick__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--space-3);
}

.recon-pick__field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.recon-pick__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.recon-pick__select {
  width: 100%;
}

.recon-pick__status,
.recon-pick__error {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}

.recon-pick__error {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  color: var(--color-danger-ink);
}

.recon-pick__empty {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: flex-start;
}

.recon-pick__foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  margin-top: var(--space-4);
}

.recon-pick__note {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
