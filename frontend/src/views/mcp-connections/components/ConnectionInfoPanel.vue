<!--
  连接信息页签：连接事实 + 验证结果 + 账本绑定 + 连接级动作。
  独立组件是因为绑定区块要在抽屉里就地展开选择表单（上游账户 → 本地账本），
  整块留在抽屉里会把单文件顶过 400 行闸门。
-->
<template>
  <section class="mcp-info">
    <McpConnectionFacts
      :auth-types="service.authTypes"
      :state-label="state.label"
      :expiry="expiry"
    />

    <p
      v-if="verify"
      class="mcp-info__verify"
      :class="{ 'is-fail': verify.status === 'fail' }"
    >
      {{ verify.text || "正在验证连接…" }}
    </p>

    <McpLedgerBindings
      v-if="hasConnection"
      :links="links"
      :loading="linksLoading"
      :pending="pending"
      :groups="accounts"
      :accounts-loading="accountsLoading"
      :accounts-error="accountsError"
      :ledgers="ledgers"
      :ledgers-loading="ledgersLoading"
      :ledgers-error="ledgersError"
      @unbind="(group, id) => emit('unbind', group, id)"
      @reconcile="link => emit('reconcile', link)"
      @bind="payload => emit('bind', payload)"
      @load-accounts="emit('load-accounts')"
      @load-ledgers="emit('load-ledgers')"
    />

    <div class="mcp-info__buttons">
      <el-button
        :loading="verify?.status === 'loading'"
        :disabled="!hasConnection || pending"
        @click="emit('verify')"
      >
        验证连接
      </el-button>
      <el-button
        v-if="service.supportsSync && healthy"
        type="primary"
        plain
        :disabled="pending"
        @click="emit('reconcile')"
      >
        去对账
      </el-button>
      <el-button
        v-if="hasConnection"
        :loading="pending"
        @click="emit('disconnect')"
      >
        断开连接
      </el-button>
    </div>
    <p v-if="!hasConnection" class="mcp-info__empty">
      在卡片上连接后即可验证与对账
    </p>
    <p class="mcp-info__footnote">断开不会删除你在第三方服务里的账户。</p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { McpAccountGroup, McpProviderLink } from "@/api/mcp";
import type { LedgerListItem } from "@/api/ledger";
import type { McpBindPayload } from "../bindingTypes";
import type { McpServiceView, McpVerifyState } from "../useMcpConnections";
import { connectionState, expiryHint } from "../mcpServices";
import McpConnectionFacts from "./ConnectionFacts.vue";
import McpLedgerBindings from "./LedgerBindings.vue";

defineOptions({ name: "McpConnectionInfoPanel" });

const props = defineProps<{
  service: McpServiceView;
  pending: boolean;
  verify: McpVerifyState | null;
  nowMs: number;
  authExpired: boolean;
  links: McpProviderLink[];
  linksLoading: boolean;
  accounts: McpAccountGroup[] | null;
  accountsLoading: boolean;
  accountsError: string;
  ledgers: LedgerListItem[];
  ledgersLoading: boolean;
  ledgersError: string;
}>();

const emit = defineEmits<{
  verify: [];
  reconcile: [link?: McpProviderLink];
  disconnect: [];
  unbind: [group: string, upstreamAccountId: string];
  bind: [payload: McpBindPayload];
  "load-accounts": [];
  "load-ledgers": [];
}>();

const canAutoRefresh = computed(
  () => props.service.connection?.has_refresh_token === true
);
const state = computed(() =>
  connectionState(
    props.service.connection?.status,
    props.service.connection?.expires_at,
    props.nowMs,
    props.authExpired,
    canAutoRefresh.value
  )
);
/** 可自愈的过期仍是健康连接：不能让「去对账」在令牌到期后消失 */
const healthy = computed(
  () => state.value.tone === "connected" || state.value.tone === "renewable"
);
const hasConnection = computed(() => props.service.connection != null);
const expiry = computed(() =>
  expiryHint(
    props.service.connection?.expires_at,
    props.nowMs,
    props.authExpired,
    canAutoRefresh.value
  )
);
</script>

<style scoped>
.mcp-info {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.mcp-info__verify {
  padding: var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  overflow-wrap: anywhere;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.mcp-info__verify.is-fail {
  color: var(--color-warning-ink);
}

.mcp-info__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.mcp-info__empty,
.mcp-info__footnote {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
