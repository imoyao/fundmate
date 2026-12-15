<!--
  默认账本设置表单：选上游账户 → 选本地账本 → 保存并去对账（连接抽屉内展开）。

  两份清单都由父层按需拉取：上游账户要打上游（打开抽屉不能自动发），本地账本
  同样是展开表单时才需要。下拉控件走通用件（McpAccountSelect / LedgerSelect），
  选项带账户组、名称、ID、默认账本胶囊与账本徽标，不再拼纯文本标签。
-->
<template>
  <form class="bind-form" @submit.prevent="submit">
    <div class="bind-form__head">
      <h4 class="bind-form__title">
        {{ mode === "rebind" ? "更换默认账本" : "设置默认账本" }}
      </h4>
      <p class="bind-form__desc">
        对账时默认和这个账本比对；之后对账仍可改选其他账本。
      </p>
    </div>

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
        <el-button link type="primary" @click="emit('load-accounts')">
          重试
        </el-button>
      </div>
      <template v-else-if="groups">
        <div v-if="accountsError" class="bind-form__error" role="alert">
          <span>{{ accountsError }}</span>
          <el-button link type="primary" @click="emit('load-accounts')">
            重试
          </el-button>
        </div>
        <McpAccountSelect
          v-model="pickedAccountKey"
          :groups="groups"
          :disabled="pending"
        />
      </template>
      <p v-else class="bind-form__status">还没有读到上游账户。</p>
      <el-button
        v-if="!groups && !accountsLoading"
        link
        type="primary"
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
        <el-button link type="primary" @click="emit('load-ledgers')">
          重试
        </el-button>
      </div>
      <template v-else>
        <LedgerSelect
          v-model="pickedLedgerId"
          :ledgers="ledgers"
          :disabled="pending"
        />
        <p v-if="!ledgers.length && !ledgersLoading" class="bind-form__status">
          还没有可选账本，请先到资产管理创建账户。
        </p>
      </template>
    </div>

    <p v-if="changeNote" class="bind-form__note">{{ changeNote }}</p>

    <div class="bind-form__actions">
      <el-button
        type="primary"
        native-type="submit"
        :loading="pending"
        :disabled="!canSubmit"
      >
        保存并去对账
      </el-button>
      <el-button :disabled="pending" @click="emit('cancel')">取消</el-button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import LedgerSelect from "@/components/LedgerSelect/index.vue";
import type { McpAccountGroup, McpProviderLink } from "@/api/mcp";
import type { LedgerListItem } from "@/api/ledger";
import type { McpBindPayload } from "../bindingTypes";
import McpAccountSelect from "./McpAccountSelect.vue";

defineOptions({ name: "McpLedgerBindForm" });

const props = defineProps<{
  mode: "create" | "rebind";
  /** 现存默认账本：选项标注已设默认，选中后提示保存后的变化 */
  links: McpProviderLink[];
  groups: McpAccountGroup[] | null;
  accountsLoading: boolean;
  accountsError: string;
  ledgers: LedgerListItem[];
  ledgersLoading: boolean;
  ledgersError: string;
  pending: boolean;
  /** 更换时的起点（账户 + 当前账本）；新建为 null */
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

/** 默认账本速查：key = `${group}:${upstream_account_id}`（与后端 links_for 同键） */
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

const chosenLedgerName = computed(() => {
  const id = pickedLedgerId.value;
  if (id == null) return "";
  const ledger = props.ledgers.find(item => item.id === id);
  return ledger ? ledger.name : `账本 #${id}`;
});

const changeNote = computed(() => {
  const bound = boundOfPicked.value;
  const ledgerId = pickedLedgerId.value;
  if (!bound || ledgerId == null) return "";
  if (bound.ledger_id === ledgerId) return "";
  const current = bound.ledger_name || `账本 #${bound.ledger_id ?? "?"}`;
  return `该账户当前默认「${current}」，保存后改为「${chosenLedgerName.value}」。`;
});

const canSubmit = computed(
  () =>
    !!pickedAccount.value &&
    pickedLedgerId.value != null &&
    !props.pending &&
    !props.accountsLoading &&
    !props.ledgersLoading
);

/** 展开表单才按需拉两份清单：上游账户清单要打上游，打开抽屉不该自动发 */
onMounted(() => {
  if (!props.groups && !props.accountsLoading) emit("load-accounts");
  if (!props.ledgers.length && !props.ledgersLoading) emit("load-ledgers");
});

/** 切到另一个已有默认账本的账户时带出它当前的账本；未绑定的账户保留当前选择 */
watch(pickedAccountKey, (key, previous) => {
  if (!previous) return;
  const link = linkByKey.value.get(key);
  if (link?.ledger_id != null) pickedLedgerId.value = link.ledger_id;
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
  padding: var(--space-4);
  margin-top: var(--space-3);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.bind-form__head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.bind-form__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
}

.bind-form__desc {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.bind-form__field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.bind-form__label {
  font-size: var(--text-label);
  font-weight: 500;
  line-height: 20px;
  color: var(--text-secondary);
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
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.bind-form__note {
  padding: var(--space-2) var(--space-3);
  color: var(--text-secondary);
  background-color: var(--bg-card);
  border-radius: var(--radius-sm);
}

.bind-form__error {
  color: var(--color-danger-ink);
}

.bind-form__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding-top: var(--space-1);
}
</style>
