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

      <section v-else class="mcp-detail__panel">
        <McpConnectionFacts
          :auth-types="service.authTypes"
          :state-label="state.label"
          :expiry="expiry"
        />

        <p
          v-if="verify"
          class="mcp-detail__verify"
          :class="{ 'is-fail': verify.status === 'fail' }"
        >
          {{ verify.text || "正在验证连接…" }}
        </p>

        <McpLedgerBindings
          v-if="hasConnection"
          :links="links"
          :loading="linksLoading"
          :pending="pending"
          @unbind="(group, id) => emit('unbind', service.provider, group, id)"
          @reconcile="link => emit('reconcile', service.provider, link)"
        />

        <div class="mcp-detail__buttons">
          <el-button
            :loading="verify?.status === 'loading'"
            :disabled="!hasConnection || pending"
            @click="emit('verify', service.provider)"
          >
            验证连接
          </el-button>
          <el-button
            v-if="service.supportsSync && healthy"
            type="primary"
            plain
            :disabled="pending"
            @click="emit('reconcile', service.provider)"
          >
            去对账
          </el-button>
          <el-button
            v-if="hasConnection"
            :loading="pending"
            @click="emit('disconnect', service.provider)"
          >
            断开连接
          </el-button>
        </div>
        <p v-if="!hasConnection" class="mcp-detail__empty">
          在卡片上连接后即可验证与对账
        </p>
        <p class="mcp-detail__footnote">断开不会删除你在第三方服务里的账户。</p>
      </section>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import type { McpProviderAction, McpProviderLink } from "@/api/mcp";
import type { McpServiceView, McpVerifyState } from "../useMcpConnections";
import { authLabel, connectionState, expiryHint } from "../mcpServices";
import ConnectionBadge from "./ConnectionBadge.vue";
import McpConnectionFacts from "./ConnectionFacts.vue";
import McpLedgerBindings from "./LedgerBindings.vue";

defineOptions({ name: "McpProviderDetailDrawer" });

const props = defineProps<{
  visible: boolean;
  service: McpServiceView | null;
  pending: boolean;
  verify: McpVerifyState | null;
  nowMs: number;
  authExpired: boolean;
  /** 该服务的账户 ↔ 账本绑定（对账差异可疑时来这里核对/解绑） */
  links: McpProviderLink[];
  linksLoading: boolean;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  verify: [provider: string];
  /** 去对账（#3328）：不带 link = 由页面判断（只有一个绑定时直接进）；
   *  带 link = 直接对这一个账户，省掉「先选账户再选账本」两步 */
  reconcile: [provider: string, link?: McpProviderLink];
  disconnect: [provider: string];
  unbind: [provider: string, group: string, upstreamAccountId: string];
}>();

type Tab = "actions" | "connection";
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
    canAutoRefresh.value
  )
);
/** 可自愈的过期仍是健康连接：不能让「去对账」在令牌到期后消失 */
const healthy = computed(
  () => state.value.tone === "connected" || state.value.tone === "renewable"
);
const hasConnection = computed(() => props.service?.connection != null);
const expiry = computed(() =>
  expiryHint(
    props.service?.connection?.expires_at,
    props.nowMs,
    props.authExpired,
    canAutoRefresh.value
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
  align-items: flex-start;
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
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.mcp-detail__group-count {
  font-size: var(--text-label);
  font-weight: 400;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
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
  font-size: var(--text-body);
  font-weight: 500;
  color: var(--text-primary);
}

.mcp-detail__sampled {
  padding: 1px 8px;
  font-size: var(--text-label);
  color: var(--color-success-ink);
  border: 1px solid var(--color-success-ink);
  border-radius: 10px;
}

.mcp-detail__action-summary,
.mcp-detail__action-auth,
.mcp-detail__empty,
.mcp-detail__footnote {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mcp-detail__action-auth {
  color: var(--text-secondary);
}

.mcp-detail__verify {
  padding: var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  overflow-wrap: anywhere;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.mcp-detail__verify.is-fail {
  color: var(--color-warning-ink);
}

.mcp-detail__buttons {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
</style>
