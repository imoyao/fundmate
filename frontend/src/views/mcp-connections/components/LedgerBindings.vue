<!--
  账本绑定区块（#3322 / 绑定选择入口）：上游账户 → 本地账本。

  为什么绑定与选择必须在这里就有入口：绑定以前只在「对账顺手 bind()」里产生，
  于是 0 条绑定时连接页既没有上游账户可选、也没有本地账本可选（对账入口又要求
  先有绑定），成了死锁。现在区块直接展开「选上游账户 → 选本地账本 → 绑定并去对账」，
  每条绑定行还能单独对账 / 换绑 / 解绑；上游账户清单只在表单展开时按需拉取。
-->
<template>
  <section class="bindings">
    <div class="bindings__head">
      <div class="bindings__heading">
        <h3 class="bindings__title">账本绑定</h3>
        <span class="bindings__count">{{ links.length }}</span>
      </div>
      <el-button
        v-if="!formOpen"
        size="small"
        type="primary"
        plain
        :disabled="pending"
        @click="openCreate"
      >
        绑定上游账户
      </el-button>
    </div>
    <p class="bindings__hint">
      每个上游账户对应一个本地账本；对账只和这里的账本比对。
    </p>

    <p v-if="loading" class="bindings__empty" role="status">正在读取绑定…</p>
    <p v-else-if="!links.length && !formOpen" class="bindings__empty">
      还没有绑定。选一个上游账户与本地账本，绑定后就能对账。
    </p>
    <ul v-else-if="links.length" class="bindings__list">
      <li
        v-for="link in links"
        :key="`${link.group}:${link.upstream_account_id}`"
        class="bindings__row"
      >
        <div class="bindings__account">
          <span class="bindings__group">{{ link.group_label }}</span>
          <span class="bindings__id">{{
            accountLabelOf(link) || link.upstream_account_id
          }}</span>
        </div>
        <div class="bindings__ledger">
          <span class="bindings__arrow" aria-hidden="true">→</span>
          <span>{{
            link.ledger_name || `账本 #${link.ledger_id ?? "?"}`
          }}</span>
        </div>
        <div class="bindings__actions">
          <el-button
            link
            type="primary"
            size="small"
            :disabled="pending"
            @click="emit('reconcile', link)"
          >
            对账
          </el-button>
          <el-button
            link
            size="small"
            :disabled="pending"
            @click="openRebind(link)"
          >
            换绑
          </el-button>
          <el-button
            link
            type="danger"
            size="small"
            :disabled="pending"
            @click="emit('unbind', link.group, link.upstream_account_id)"
          >
            解绑
          </el-button>
        </div>
      </li>
    </ul>

    <LedgerBindForm
      v-if="formOpen"
      :key="formKey"
      :mode="formMode"
      :links="links"
      :groups="groups"
      :accounts-loading="accountsLoading"
      :accounts-error="accountsError"
      :ledgers="ledgers"
      :ledgers-loading="ledgersLoading"
      :ledgers-error="ledgersError"
      :pending="pending"
      :seed="formSeed"
      @submit="payload => emit('bind', payload)"
      @cancel="formOpen = false"
      @load-accounts="emit('load-accounts')"
      @load-ledgers="emit('load-ledgers')"
    />
  </section>
</template>

<script setup lang="ts">
import { ref } from "vue";
import type { McpAccountGroup, McpProviderLink } from "@/api/mcp";
import type { LedgerListItem } from "@/api/ledger";
import type { McpBindPayload } from "../bindingTypes";
import LedgerBindForm from "./LedgerBindForm.vue";

defineOptions({ name: "McpLedgerBindings" });

const props = defineProps<{
  links: McpProviderLink[];
  loading: boolean;
  /** 解绑 / 绑定的请求在途：禁用动作，避免连点 */
  pending: boolean;
  /** 上游账户清单；null = 还没读（按需拉，打开抽屉不自动打上游） */
  groups: McpAccountGroup[] | null;
  accountsLoading: boolean;
  accountsError: string;
  /** 本地账本候选（绑定落点） */
  ledgers: LedgerListItem[];
  ledgersLoading: boolean;
  ledgersError: string;
}>();

const emit = defineEmits<{
  unbind: [group: string, upstreamAccountId: string];
  reconcile: [link: McpProviderLink];
  bind: [payload: McpBindPayload];
  "load-accounts": [];
  "load-ledgers": [];
}>();

const formOpen = ref(false);
const formMode = ref<"create" | "rebind">("create");
const formKey = ref(0);
const formSeed = ref<{
  group: string;
  upstreamAccountId: string;
  ledgerId: number | null;
} | null>(null);

/** 账户名优先（上游账户名是用户认得的那串），没有名字回退 id */
function accountLabelOf(link: McpProviderLink): string {
  for (const group of props.groups ?? []) {
    if (group.group !== link.group) continue;
    const found = group.accounts.find(
      account => account.id === link.upstream_account_id
    );
    if (found) return found.name || found.id;
  }
  return link.upstream_account_id;
}

function openCreate(): void {
  formMode.value = "create";
  formSeed.value = null;
  formKey.value += 1;
  formOpen.value = true;
}

function openRebind(link: McpProviderLink): void {
  formMode.value = "rebind";
  formSeed.value = {
    group: link.group,
    upstreamAccountId: link.upstream_account_id,
    ledgerId: link.ledger_id
  };
  formKey.value += 1;
  formOpen.value = true;
}
</script>

<style scoped>
.bindings {
  padding: var(--space-3);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.bindings__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
}

.bindings__heading {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.bindings__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.bindings__count {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.bindings__hint,
.bindings__empty {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.bindings__list {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.bindings__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) 0;
}

.bindings__row + .bindings__row {
  border-top: 1px solid var(--border-subtle);
}

.bindings__account {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
  min-width: 0;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.bindings__group {
  font-weight: 500;
}

.bindings__id {
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}

.bindings__ledger {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
  margin-left: auto;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bindings__arrow {
  color: var(--text-tertiary-ink);
}

.bindings__actions {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}
</style>
