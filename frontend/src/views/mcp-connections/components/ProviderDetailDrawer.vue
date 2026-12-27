<!--
  服务详情抽屉：动作清单 + 连接信息两档。按 owner 拍板，连接入口留在卡片，
  这里只做验证 / 同步 / 断开——抽屉里没有第二个「连接」按钮。
  动作来自后端定义表；sampled 标记来自 tools/list 采样，两者不混为一谈。
-->
<template>
  <el-drawer
    :model-value="visible"
    size="640px"
    direction="rtl"
    destroy-on-close
    @update:model-value="onVisibleChange"
  >
    <template #header>
      <div v-if="service" class="mcp-detail__head">
        <span class="mcp-detail__icon" aria-hidden="true">{{
          brandInitial
        }}</span>
        <div class="mcp-detail__heading">
          <h2 class="mcp-detail__name">{{ service.name }}</h2>
          <p class="mcp-detail__desc">{{ service.description }}</p>
        </div>
        <ConnectionBadge :label="state.label" :tone="state.tone" />
      </div>
    </template>

    <div v-if="service" class="mcp-detail">
      <SegmentedControl
        v-model="tab"
        :options="tabOptions"
        aria-label="服务详情视图"
      />

      <section v-if="tab === 'actions'" class="mcp-detail__panel">
        <div
          v-for="group in groupedActions"
          :key="group.name"
          class="mcp-detail__group"
        >
          <h3 class="mcp-detail__group-title">
            {{ group.name }}
            <span class="mcp-detail__group-count">{{
              group.items.length
            }}</span>
          </h3>
          <ul class="mcp-detail__actions">
            <li
              v-for="action in group.items"
              :key="action.action_key"
              class="mcp-detail__action"
            >
              <div class="mcp-detail__action-line">
                <span
                  class="mcp-detail__action-name"
                  :title="action.tool_name ?? action.action_key"
                >
                  {{ action.name }}
                </span>
                <span v-if="action.sampled" class="mcp-detail__sampled"
                  >已校验</span
                >
              </div>
              <p class="mcp-detail__action-summary">{{ action.summary }}</p>
              <p class="mcp-detail__action-auth">
                {{ authSummary(action.auth_types) }}
              </p>
            </li>
          </ul>
        </div>
        <p v-if="!service.actions.length" class="mcp-detail__empty">
          连接后可查看具体动作
        </p>
      </section>

      <ConnectionInfoPanel
        v-else
        :service="service"
        :pending="pending"
        :verify="verify"
        :now-ms="nowMs"
        :auth-expired="authExpired"
        :links="links"
        :links-loading="linksLoading"
        :accounts="accounts"
        :accounts-loading="accountsLoading"
        :accounts-error="accountsError"
        :ledgers="ledgers"
        :ledgers-loading="ledgersLoading"
        :ledgers-error="ledgersError"
        :ima-target="imaTarget"
        :ima-candidates="imaCandidates"
        :ima-candidates-loading="imaCandidatesLoading"
        :ima-candidates-error="imaCandidatesError"
        @verify="emit('verify', service.provider)"
        @reconcile="link => emit('reconcile', service.provider, link)"
        @disconnect="emit('disconnect', service.provider)"
        @unbind="(group, id) => emit('unbind', service.provider, group, id)"
        @bind="payload => emit('bind', service.provider, payload)"
        @load-accounts="emit('load-accounts', service.provider)"
        @load-ledgers="emit('load-ledgers')"
        @load-ima-candidates="emit('load-ima-candidates')"
        @save-ima-target="id => emit('save-ima-target', id)"
        @clear-ima-target="emit('clear-ima-target')"
      />
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import type {
  McpAccountGroup,
  McpProviderAction,
  McpProviderLink
} from "@/api/mcp";
import type { ImaKnowledgeBase } from "@/api/mcp";
import type { LedgerListItem } from "@/api/ledger";
import type { McpBindPayload } from "../bindingTypes";
import type { McpServiceView, McpVerifyState } from "../useMcpConnections";
import { authLabel, connectionState } from "../mcpServices";
import ConnectionBadge from "./ConnectionBadge.vue";
import ConnectionInfoPanel from "./ConnectionInfoPanel.vue";

defineOptions({ name: "McpProviderDetailDrawer" });

const props = defineProps<{
  visible: boolean;
  service: McpServiceView | null;
  pending: boolean;
  verify: McpVerifyState | null;
  nowMs: number;
  authExpired: boolean;
  /** 该服务的账户 ↔ 默认账本（对账差异可疑时来这里更换/移除） */
  links: McpProviderLink[];
  linksLoading: boolean;
  /** 上游账户清单（按需拉取） */
  accounts: McpAccountGroup[] | null;
  accountsLoading: boolean;
  accountsError: string;
  /** 本地账本候选（默认账本落点） */
  ledgers: LedgerListItem[];
  ledgersLoading: boolean;
  ledgersError: string;
  imaTarget: { id: string; name: string } | null;
  imaCandidates: ImaKnowledgeBase[] | null;
  imaCandidatesLoading: boolean;
  imaCandidatesError: string;
}>();

type Tab = "actions" | "connection";

const emit = defineEmits<{
  "update:visible": [value: boolean];
  verify: [provider: string];
  /** 去对账（#3328）：带 link = 直接对这一个账户的默认账本；
   *  不带 link = 由页面判断（有唯一默认账本就直接进，否则带 provider 进对账页选择态） */
  reconcile: [provider: string, link?: McpProviderLink];
  bind: [provider: string, payload: McpBindPayload];
  "load-accounts": [provider: string];
  "load-ledgers": [];
  disconnect: [provider: string];
  unbind: [provider: string, group: string, upstreamAccountId: string];
  "load-ima-candidates": [];
  "save-ima-target": [knowledgeBaseId: string];
  "clear-ima-target": [];
}>();

const tab = ref<Tab>("actions");
watch(
  () => props.visible,
  open => {
    if (open) tab.value = "actions";
  }
);

const canAutoRefresh = computed(
  () => props.service?.connection?.has_refresh_token === true
);
const state = computed(() =>
  connectionState(
    props.service?.connection?.status,
    props.service?.connection?.expires_at,
    props.nowMs,
    props.authExpired,
    canAutoRefresh.value,
    props.service?.preferredAuthType
  )
);
const brandInitial = computed(() =>
  (props.service?.name ?? "").replace(/[（(].*$/, "").slice(0, 1)
);
const tabOptions = computed(() => [
  {
    label: "动作清单",
    value: "actions" as const,
    count: props.service?.actions.length ?? 0
  },
  { label: "连接信息", value: "connection" as const }
]);

const groupedActions = computed(() => {
  const groups: { name: string; items: McpProviderAction[] }[] = [];
  for (const action of props.service?.actions ?? []) {
    let group = groups.find(item => item.name === action.capability_group);
    if (!group) {
      group = { name: action.capability_group, items: [] };
      groups.push(group);
    }
    group.items.push(action);
  }
  return groups;
});

function authSummary(types: string[]): string {
  if (!types.length) return "按服务认证方式";
  return types.map(authLabel).join(" / ") + " 可用";
}

function onVisibleChange(value: boolean): void {
  emit("update:visible", value);
}
</script>

<style scoped>
.mcp-detail__head {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  min-width: 0;

  /* el-drawer__header 的首个子元素会被 `flex: 1` 撑满整行，「已连接」徽章随之
     贴到最右侧，正好和抽屉自带的关闭按钮挤在一起（视觉上打架）。这里给徽章
     让出 16px 呼吸位，并把它的垂直中心对齐到关闭按钮（原来是 flex-start，
     会顶在右上角、和居中的 × 错位）。 */
  padding-right: var(--space-4);
}

.mcp-detail__icon {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 44px;
  height: 44px;
  font-size: var(--text-num-strong);
  font-weight: 600;
  color: var(--brand-700);
  background-color: var(--bg-soft);
  border-radius: var(--radius-md);
}

.mcp-detail__heading {
  flex: 1;
  min-width: 0;
}

.mcp-detail__name {
  margin: 0;
  font-size: var(--text-heading);
  font-weight: 600;
  color: var(--text-primary);
}

.mcp-detail__desc {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mcp-detail {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.mcp-detail__panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.mcp-detail__group-title {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin: 0 0 var(--space-2);
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
}

.mcp-detail__group-count {
  padding: 1px 8px;
  font-size: var(--text-label);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  line-height: 18px;
  color: var(--text-secondary);
  background-color: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.mcp-detail__actions {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.mcp-detail__action {
  padding: var(--space-3);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.mcp-detail__action-line {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.mcp-detail__action-name {
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.mcp-detail__sampled {
  padding: 1px 8px;
  font-size: var(--text-label);
  line-height: 18px;
  color: var(--color-success-ink);
  border: 1px solid var(--color-success-ink);
  border-radius: var(--radius-pill);
}

.mcp-detail__action-summary,
.mcp-detail__action-auth,
.mcp-detail__empty {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mcp-detail__action-auth {
  color: var(--text-secondary);
}
</style>
