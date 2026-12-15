<!--
  绑定表单：选上游账户 → 选本地账本 → 绑定并去对账（连接抽屉内展开）。

  两份清单都由父层按需拉取：上游账户要打上游（打开抽屉不能自动发），本地账本是
  轻量读但同样只在展开表单时才需要。已绑定的上游账户会在选项里标出当前账本，
  再选另一个账本保存就是换绑（后端同键 upsert 覆盖落点）。
-->
<template>
  <form class="bind-form" @submit.prevent="submit">
    <h4 class="bind-form__title">
      {{ mode === "rebind" ? "换绑账本" : "绑定上游账户" }}
    </h4>

    <div class="bind-form__field">
      <span class="bind-form__label">上游账户</span>
      <p
        v-if="accountsLoading && !groups"
        class="bind-form__status"
        role="status"
      >
        正在读取上游账户…
      </p>
      <div
        v-else-if="accountsError && !groups"
        class="bind-form__error"
        role="alert"
      >
        <span>{{ accountsError }}</span>
        <el-button
          link
          type="primary"
          size="small"
          @click="emit('load-accounts')"
        >
          重试
        </el-button>
      </div>
      <template v-else-if="groups">
        <div v-if="accountsError" class="bind-form__error" role="alert">
          <span>{{ accountsError }}</span>
          <el-button
            link
            type="primary"
            size="small"
            @click="emit('load-accounts')"
          >
            重试
          </el-button>
        </div>
        <el-select
          v-model="pickedAccountKey"
          class="bind-form__select"
          filterable
          placeholder="选择上游账户"
        >
          <el-option-group
            v-for="group in groups"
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
        <p v-if="boundOfPicked" class="bind-form__note">
          该账户已绑定「{{
            boundOfPicked.ledger_name || `账本 #${boundOfPicked.ledger_id}`
          }}」；保存后改绑到所选账本。
        </p>
      </template>
      <p v-else class="bind-form__status">还没有读到上游账户。</p>
      <el-button
        v-if="!groups && !accountsLoading"
        link
        type="primary"
        size="small"
        @click="emit('load-accounts')"
      >
        {{ accountsError ? "重新读取上游账户" : "读取上游账户" }}
      </el-button>
    </div>

    <div class="bind-form__field">
      <span class="bind-form__label">本地账本</span>
      <p
        v-if="ledgersLoading && !ledgers.length"
        class="bind-form__status"
        role="status"
      >
        正在读取本地账本…
      </p>
      <div
        v-else-if="ledgersError && !ledgers.length"
        class="bind-form__error"
        role="alert"
      >
        <span>{{ ledgersError }}</span>
        <el-button
          link
          type="primary"
          size="small"
          @click="emit('load-ledgers')"
        >
          重试
        </el-button>
      </div>
      <el-select
        v-else
        v-model="pickedLedgerId"
        class="bind-form__select"
        filterable
        placeholder="选择本地账本"
      >
        <el-option
          v-for="ledger in ledgers"
          :key="ledger.id"
          :label="ledgerOptionLabel(ledger)"
          :value="ledger.id"
        />
      </el-select>
    </div>

    <div class="bind-form__actions">
      <el-button
        type="primary"
        size="small"
        native-type="submit"
        :loading="pending"
        :disabled="!canSubmit"
      >
        {{ mode === "rebind" ? "换绑并去对账" : "绑定并去对账" }}
      </el-button>
      <el-button size="small" :disabled="pending" @click="emit('cancel')">
        取消
      </el-button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { McpAccountGroup, McpProviderLink } from "@/api/mcp";
import type { LedgerListItem } from "@/api/ledger";
import type { McpBindPayload } from "../bindingTypes";
import { resolveLedgerBadge } from "@/utils/ledger";

defineOptions({ name: "McpLedgerBindForm" });

const props = defineProps<{
  mode: "create" | "rebind";
  /** 现存绑定：选项标注已绑账本，选中后提示「保存后改绑」 */
  links: McpProviderLink[];
  groups: McpAccountGroup[] | null;
  accountsLoading: boolean;
  accountsError: string;
  ledgers: LedgerListItem[];
  ledgersLoading: boolean;
  ledgersError: string;
  pending: boolean;
  /** 换绑时的起点（账户 + 当前账本）；新建为 null */
  seed: {
    group: string;
    upstreamAccountId: string;
    ledgerId: number | null;
  } | null;
}>();

const emit = defineEmits<{
  submit: [payload: McpBindPayload];
  cancel: [];
  "load-accounts": [];
  "load-ledgers": [];
}>();

function accountKey(group: string, id: string): string {
  return `${group}:${id}`;
}

const pickedAccountKey = ref(
  props.seed ? accountKey(props.seed.group, props.seed.upstreamAccountId) : ""
);
const pickedLedgerId = ref<number | null>(props.seed?.ledgerId ?? null);

/** 绑定速查：key = `${group}:${upstream_account_id}`（与后端 links_for 同键） */
const linkByKey = computed(
  () =>
    new Map(
      props.links.map(link => [
        accountKey(link.group, link.upstream_account_id),
        link
      ])
    )
);

const pickedAccount = computed(() => {
  const key = pickedAccountKey.value;
  for (const group of props.groups ?? []) {
    for (const account of group.accounts) {
      if (accountKey(group.group, account.id) === key) {
        return { group: group.group, id: account.id, name: account.name };
      }
    }
  }
  return null;
});

const boundOfPicked = computed(
  () => linkByKey.value.get(pickedAccountKey.value) ?? null
);

const canSubmit = computed(
  () =>
    !!pickedAccount.value &&
    pickedLedgerId.value != null &&
    !props.pending &&
    !props.accountsLoading &&
    !props.ledgersLoading
);

function accountOptionLabel(
  group: string,
  account: { id: string; name: string }
): string {
  const name = (account.name || "").trim();
  const label =
    name && name !== account.id ? `${name}（${account.id}）` : account.id;
  const bound = linkByKey.value.get(accountKey(group, account.id));
  if (!bound) return label;
  return `${label} · 已绑 ${
    bound.ledger_name || `账本 #${bound.ledger_id ?? "?"}`
  }`;
}

function ledgerOptionLabel(ledger: LedgerListItem): string {
  const badge = resolveLedgerBadge({
    channelCategory: ledger.channel_category,
    type: ledger.ledger_type
  });
  return badge.label ? `${ledger.name} · ${badge.label}` : ledger.name;
}

/** 展开表单才按需拉两份清单：上游账户清单要打上游，打开抽屉不该自动发 */
onMounted(() => {
  if (!props.groups && !props.accountsLoading) emit("load-accounts");
  if (!props.ledgers.length && !props.ledgersLoading) emit("load-ledgers");
});

/** 选中已绑定的账户时带出它当前的账本：换绑时多数是「从 A 改到 B」，起点要可见 */
watch(pickedAccountKey, key => {
  const link = linkByKey.value.get(key);
  if (link?.ledger_id) pickedLedgerId.value = link.ledger_id;
});

function submit(): void {
  const account = pickedAccount.value;
  const ledgerId = pickedLedgerId.value;
  if (!account || ledgerId == null || !canSubmit.value) return;
  emit("submit", {
    group: account.group,
    upstreamAccountId: account.id,
    accountName: account.name || account.id,
    ledgerId
  });
}
</script>

<style scoped>
.bind-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3);
  margin-top: var(--space-3);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.bind-form__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.bind-form__field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.bind-form__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bind-form__select {
  width: 100%;
}

.bind-form__status,
.bind-form__error,
.bind-form__note {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
}

.bind-form__status,
.bind-form__note {
  color: var(--text-tertiary-ink);
}

.bind-form__error {
  color: var(--color-danger-ink);
}

.bind-form__actions {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}
</style>
