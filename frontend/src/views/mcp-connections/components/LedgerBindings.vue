<!--
  默认账本区块：记录每个上游账户「默认和哪个本地账本对账」。

  口径（2026-12-15 重设计）：对账 = 选一个上游账户 × 选一个本地账本比对持仓，
  不要求事先绑定；对账时选的账本会被后端记为这里的默认值，下次点「对账」直接
  按它开始，仍可改选其他账本。所以这里的文案只解释「默认/快捷」，不写「只能」。
-->
<template>
  <section class="dfl">
    <div class="dfl__head">
      <div class="dfl__heading">
        <h3 class="dfl__title">默认账本</h3>
        <span class="dfl__count">{{ links.length }}</span>
      </div>
      <el-button
        v-if="!formOpen"
        link
        type="primary"
        class="dfl__add"
        :disabled="pending"
        @click="openCreate"
      >
        <IconifyIconOffline icon="ep:plus" class="dfl__add-icon" />
        设置默认
      </el-button>
    </div>
    <p class="dfl__desc">
      对账时选过的账本会记在这里，下次可直接按它开始；每次对账仍可改选其他账本。
    </p>

    <p v-if="loading" class="dfl__state" role="status">正在读取默认账本…</p>
    <p v-else-if="!links.length && !formOpen" class="dfl__empty">
      还没有默认账本。点「去对账」并选好本地账本后会自动记下。
    </p>
    <ul v-else-if="links.length" class="dfl__list">
      <li
        v-for="link in links"
        :key="`${link.group}:${link.upstream_account_id}`"
        class="dfl-row"
      >
        <div class="dfl-row__main">
          <div class="dfl-row__line">
            <span class="dfl-row__group">{{ link.group_label }}</span>
            <span class="dfl-row__account">{{ displayAccount(link) }}</span>
            <span v-if="accountIdOf(link)" class="dfl-row__id">{{
              link.upstream_account_id
            }}</span>
          </div>
          <div class="dfl-row__line dfl-row__line--ledger">
            <span class="dfl-row__label">默认账本</span>
            <AssetTypeBadge
              v-if="ledgerOf(link)"
              :channel-category="ledgerOf(link)?.channel_category ?? undefined"
              :type="ledgerOf(link)?.ledger_type"
              variant="light"
            />
            <span class="dfl-row__ledger">{{ ledgerNameOf(link) }}</span>
          </div>
        </div>
        <div class="dfl-row__actions">
          <el-button
            link
            type="primary"
            class="dfl-row__action"
            :disabled="pending"
            @click="emit('reconcile', link)"
          >
            对账
          </el-button>
          <el-button
            link
            class="dfl-row__action dfl-row__action--muted"
            :disabled="pending"
            @click="openRebind(link)"
          >
            更换
          </el-button>
          <el-button
            link
            class="dfl-row__action dfl-row__action--danger"
            :disabled="pending"
            @click="emit('unbind', link.group, link.upstream_account_id)"
          >
            移除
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
import { IconifyIconOffline } from "@/components/ReIcon";
import AssetTypeBadge from "@/components/AssetTypeBadge/index.vue";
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

function accountEntryOf(link: McpProviderLink) {
  for (const group of props.groups ?? []) {
    if (group.group !== link.group) continue;
    const found = group.accounts.find(
      account => account.id === link.upstream_account_id
    );
    if (found) return found;
  }
  return null;
}

/** 账户名优先（上游账户名是用户认得的那串）；没有名字回退 id */
function displayAccount(link: McpProviderLink): string {
  const entry = accountEntryOf(link);
  const name = (entry?.name || "").trim();
  if (name && name !== link.upstream_account_id) return name;
  return link.upstream_account_id;
}

/** 名称与 id 不同时把 id 作为弱化尾注补出，未被上游清单命中时不在行内重复 id */
function accountIdOf(link: McpProviderLink): string {
  return displayAccount(link) === link.upstream_account_id
    ? ""
    : link.upstream_account_id;
}

function ledgerOf(link: McpProviderLink): LedgerListItem | null {
  if (link.ledger_id == null) return null;
  return props.ledgers.find(item => item.id === link.ledger_id) ?? null;
}

function ledgerNameOf(link: McpProviderLink): string {
  if (link.ledger_name) return link.ledger_name;
  const ledger = ledgerOf(link);
  if (ledger) return ledger.name;
  return link.ledger_id == null ? "未指定账本" : `账本 #${link.ledger_id}`;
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
.dfl {
  min-width: 0;
}

.dfl__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
}

.dfl__heading {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  min-width: 0;
}

.dfl__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
}

.dfl__count {
  padding: 1px 8px;
  font-size: var(--text-label);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  line-height: 18px;
  color: var(--text-secondary);
  background-color: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.dfl__add {
  font-size: var(--text-label);
  font-weight: 500;
}

.dfl__add-icon {
  margin-right: var(--space-1);
}

.dfl__desc,
.dfl__state,
.dfl__empty {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.dfl__state {
  color: var(--text-secondary);
}

.dfl__empty {
  padding: var(--space-3) var(--space-4);
  margin-top: var(--space-3);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.dfl__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-3) 0 0;
  list-style: none;
}

.dfl-row {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  transition:
    border-color 150ms ease,
    box-shadow 150ms ease;
}

.dfl-row:hover {
  border-color: var(--border-default);
  box-shadow: var(--shadow-raised);
}

.dfl-row__main {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.dfl-row__line {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  min-width: 0;
}

.dfl-row__group {
  flex-shrink: 0;
  padding: 1px 8px;
  font-size: var(--text-label);
  font-weight: 500;
  line-height: 18px;
  color: var(--text-secondary);
  background-color: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.dfl-row__account {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 500;
  line-height: 20px;
  color: var(--text-primary);
  white-space: nowrap;
}

.dfl-row__id {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 20px;
  color: var(--text-tertiary-ink);
}

.dfl-row__label {
  flex-shrink: 0;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-tertiary-ink);
}

.dfl-row__ledger {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  line-height: 20px;
  color: var(--text-primary);
  white-space: nowrap;
}

.dfl-row__actions {
  display: flex;
  flex-shrink: 0;
  gap: var(--space-1);
  align-items: center;
}

.dfl-row__action {
  padding: 0 6px;
  font-size: var(--text-label);
  font-weight: 500;
}

.dfl-row__action--muted {
  --el-button-text-color: var(--text-secondary);
  --el-button-hover-link-text-color: var(--text-primary);

  color: var(--text-secondary);
}

.dfl-row__action--muted:hover {
  color: var(--text-primary);
}

.dfl-row__action--danger {
  --el-button-text-color: var(--color-danger-ink);
  --el-button-hover-link-text-color: var(--color-danger-ink);

  color: var(--color-danger-ink);
}
</style>
