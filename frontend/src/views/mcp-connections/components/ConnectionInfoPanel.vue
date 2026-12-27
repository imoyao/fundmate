<!--
  连接信息页签：连接状态 + 默认账本 + 连接级动作。

  版式对齐（2026-12-15 重设计）：
  - 抽屉内所有区块标题统一 14/600，正文/值 14，说明/标签 13；
  - 「默认账本」只表达默认与快捷，对账不依赖绑定；
  - **仅支持账户同步的服务**（天天基金 / 同花顺投资账本，即 ``supportsSync``）才展示
    「默认账本」区块；且慢 / 万得等只是数据查询、没有上游账户与账本对账，不显示。
  - 「断开连接」按 design.md 危险按钮做幽灵强调（危险描边 + 悬停实底），
    与右侧常规动作拉开距离，避免误触。
-->
<template>
  <section class="mcp-info">
    <section class="mcp-info__block">
      <h3 class="mcp-info__section-title">连接状态</h3>
      <McpConnectionFacts
        :auth-types="service.authTypes"
        :state-label="state.label"
        :expiry="expiry"
      />
      <SoftBanner
        v-if="verify"
        class="mcp-info__verify"
        dense
        :variant="verify.status === 'fail' ? 'danger' : 'info'"
        :icon="
          verify.status === 'fail' ? 'ep:warning-filled' : 'ep:info-filled'
        "
      >
        {{ verify.text || "正在验证连接…" }}
      </SoftBanner>
    </section>

    <ImaTargetKb
      v-if="hasConnection && service.provider === 'ima'"
      :target="imaTarget"
      :candidates="imaCandidates"
      :loading="imaCandidatesLoading"
      :error="imaCandidatesError"
      :pending="pending"
      @load-candidates="emit('load-ima-candidates')"
      @save="id => emit('save-ima-target', id)"
      @clear="emit('clear-ima-target')"
    />

    <McpLedgerBindings
      v-if="hasConnection && service.supportsSync"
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

    <footer class="mcp-info__foot">
      <div class="mcp-info__actions">
        <el-button
          v-if="hasConnection"
          class="mcp-info__danger"
          :loading="pending"
          @click="emit('disconnect')"
        >
          断开连接
        </el-button>
        <div class="mcp-info__primary-actions">
          <el-button
            v-if="hasConnection"
            :loading="verify?.status === 'loading'"
            :disabled="pending"
            @click="emit('verify')"
          >
            验证连接
          </el-button>
          <el-button
            v-if="service.supportsSync && healthy"
            type="primary"
            :disabled="pending"
            @click="emit('reconcile')"
          >
            去对账
          </el-button>
        </div>
      </div>
      <p v-if="!hasConnection" class="mcp-info__empty">
        在卡片上连接后即可验证与对账
      </p>
      <p class="mcp-info__footnote">断开不会删除你在第三方服务里的账户。</p>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import SoftBanner from "@/components/SoftBanner/index.vue";
import type {
  ImaKnowledgeBase,
  McpAccountGroup,
  McpProviderLink
} from "@/api/mcp";
import type { LedgerListItem } from "@/api/ledger";
import type { McpBindPayload } from "../bindingTypes";
import type { McpServiceView, McpVerifyState } from "../useMcpConnections";
import { connectionState, expiryHint } from "../mcpServices";
import McpConnectionFacts from "./ConnectionFacts.vue";
import McpLedgerBindings from "./LedgerBindings.vue";
import ImaTargetKb from "./ImaTargetKb.vue";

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
  imaTarget: { id: string; name: string } | null;
  imaCandidates: ImaKnowledgeBase[] | null;
  imaCandidatesLoading: boolean;
  imaCandidatesError: string;
}>();

const emit = defineEmits<{
  verify: [];
  reconcile: [link?: McpProviderLink];
  disconnect: [];
  unbind: [group: string, upstreamAccountId: string];
  bind: [payload: McpBindPayload];
  "load-accounts": [];
  "load-ledgers": [];
  "load-ima-candidates": [];
  "save-ima-target": [knowledgeBaseId: string];
  "clear-ima-target": [];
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
    canAutoRefresh.value,
    props.service.preferredAuthType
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
    canAutoRefresh.value,
    props.service.preferredAuthType
  )
);
</script>

<style scoped>
.mcp-info {
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
}

.mcp-info__block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.mcp-info__section-title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
  color: var(--text-primary);
}

.mcp-info__verify {
  margin-top: var(--space-1);
}

.mcp-info__foot {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}

.mcp-info__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: space-between;
}

.mcp-info__primary-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-left: auto;
}

/* 危险按钮（design.md「Button · 危险按钮」）：幽灵描边 + 悬停危险色实底 */
.mcp-info__danger {
  --el-button-bg-color: transparent;
  --el-button-border-color: var(--color-danger);
  --el-button-text-color: var(--color-danger-ink);
  --el-button-hover-bg-color: var(--color-danger);
  --el-button-hover-border-color: var(--color-danger);
  --el-button-hover-text-color: var(--text-inverse);
  --el-button-active-bg-color: var(--color-danger);
  --el-button-active-border-color: var(--color-danger);
  --el-button-active-text-color: var(--text-inverse);
}

.mcp-info__danger:focus-visible {
  box-shadow: var(--focus-ring);
}

.mcp-info__empty,
.mcp-info__footnote {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
