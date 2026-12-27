<!--
  应用市场卡片：只回答「这是什么 / 能干什么 / 连没连」。

  连接入口留在卡片（owner 拍板）：主按钮走服务声明的默认认证方式，双认证服务
  才多一个显式切换入口；API Key 输入框就地展开，不回显、不落 localStorage。
  验证 / 同步 / 断开这些连接后的动作全部在详情抽屉，卡片不再堆工具墙。
-->
<template>
  <article
    class="mcp-card"
    :class="{ 'mcp-card--target': highlighted }"
    :data-provider="service.provider"
  >
    <div class="mcp-card__head">
      <div class="mcp-card__brand">
        <span class="mcp-card__icon" aria-hidden="true">{{
          brandInitial
        }}</span>
        <div class="mcp-card__titles">
          <h3 class="mcp-card__name">{{ service.name }}</h3>
          <p class="mcp-card__desc">{{ service.description }}</p>
        </div>
      </div>
      <ConnectionBadge :label="state.label" :tone="state.tone" />
    </div>

    <ul v-if="visibleCaps.length" class="mcp-card__caps">
      <li v-for="cap in visibleCaps" :key="cap.group" class="mcp-card__cap">
        {{ cap.group }}
        <span class="mcp-card__cap-count">{{ cap.count }}</span>
      </li>
      <li v-if="hiddenCapCount" class="mcp-card__cap mcp-card__cap--more">
        +{{ hiddenCapCount }}
      </li>
    </ul>
    <p v-else class="mcp-card__empty">连接后可查看可用能力</p>

    <p
      v-if="expiry"
      class="mcp-card__hint"
      :class="{
        'mcp-card__hint--warn': expiringSoon || state.tone === 'problem'
      }"
    >
      {{ expiry }}
    </p>
    <p
      v-if="service.connection?.last_error_kind"
      class="mcp-card__hint mcp-card__hint--warn"
    >
      上次连接异常，建议重新连接
    </p>

    <ApiKeyField
      v-if="showKeyInput && !healthy"
      class="mcp-card__key"
      :provider="service.provider"
      :pending="pending"
      @save="onSaveKey"
      @cancel="showKeyInput = false"
    />

    <div v-else class="mcp-card__actions">
      <template v-if="healthy">
        <!-- #3303：临期预警阶段就给续期，不等翻成过期态再处置 -->
        <el-button
          v-if="expiringSoon"
          type="primary"
          plain
          :loading="pending"
          @click="onRenew"
        >
          立即续期
        </el-button>
        <el-button
          v-if="service.supportsSync"
          type="primary"
          @click="emit('reconcile', service.provider)"
        >
          去对账
        </el-button>
        <el-button
          type="primary"
          plain
          @click="emit('open-detail', service.provider)"
        >
          查看详情
        </el-button>
      </template>
      <template v-else>
        <el-button type="primary" :loading="pending" @click="onPrimaryConnect">
          {{ connectLabel }}
        </el-button>
        <el-button
          v-if="canSwitchAuth"
          :disabled="pending"
          @click="onSwitchAuth"
        >
          {{ switchAuthLabel }}
        </el-button>
      </template>
      <button
        v-if="!healthy"
        type="button"
        class="mcp-card__detail"
        @click="emit('open-detail', service.provider)"
      >
        动作详情
      </button>
    </div>

    <p
      v-if="verify"
      class="mcp-card__verify"
      :class="{ 'mcp-card__verify--fail': verify.status === 'fail' }"
    >
      {{ verify.text || "正在验证连接…" }}
    </p>
  </article>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { McpVerifyState, McpServiceView } from "../useMcpConnections";
import {
  connectButtonLabel,
  connectionState,
  expiryHint,
  isExpiringSoon
} from "../mcpServices";
import ApiKeyField from "./ApiKeyField.vue";
import ConnectionBadge from "./ConnectionBadge.vue";

defineOptions({ name: "McpServiceCard" });

const props = defineProps<{
  service: McpServiceView;
  pending: boolean;
  verify: McpVerifyState | null;
  /** 页面心跳钟：临期 / 过期徽章到点自动翻面 */
  nowMs: number;
  authExpired: boolean;
  /** 深链 ?provider= 指向本卡（#1679）：高亮一下，免得用户在几张卡里找 */
  highlighted?: boolean;
}>();

const emit = defineEmits<{
  "open-detail": [provider: string];
  /** 去对账：卡片直跳对账页（无默认账本时由对账页选择态接住，不再强制先绑定） */
  reconcile: [provider: string];
  "connect-oauth": [provider: string];
  "connect-cli": [provider: string];
  "connect-static": [
    payload: { provider: string; apiKey: string; clientId?: string }
  ];
}>();

const showKeyInput = ref(false);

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
/** 可自愈的过期仍是健康连接：动作分支不能按 tone === "connected" 死判，
    否则 token 一过 5 分钟卡片就只剩「重新授权」，把能用的连接说成坏的 */
const healthy = computed(
  () => state.value.tone === "connected" || state.value.tone === "renewable"
);
const expiry = computed(() =>
  expiryHint(
    props.service.connection?.expires_at,
    props.nowMs,
    props.authExpired,
    canAutoRefresh.value,
    props.service.preferredAuthType
  )
);
const expiringSoon = computed(
  () =>
    !canAutoRefresh.value &&
    state.value.tone === "connected" &&
    isExpiringSoon(props.service.connection?.expires_at, props.nowMs)
);
const connectLabel = computed(() =>
  connectButtonLabel(state.value.tone, props.service.preferredAuthType)
);
const visibleCaps = computed(() => props.service.capabilities.slice(0, 3));
const hiddenCapCount = computed(() =>
  Math.max(0, props.service.capabilities.length - visibleCaps.value.length)
);
const canSwitchAuth = computed(() => props.service.authTypes.length > 1);
const switchAuthLabel = computed(() => {
  const alternate = props.service.authTypes.find(
    type => type !== props.service.preferredAuthType
  );
  if (alternate === "oauth2") return "改用浏览器授权";
  if (alternate === "cli_login") return "改用扫码登录";
  return "改用 API Key";
});
const brandInitial = computed(() =>
  props.service.name.replace(/[（(].*$/, "").slice(0, 1)
);

function emitConnect(): void {
  if (props.service.preferredAuthType === "oauth2") {
    emit("connect-oauth", props.service.provider);
    return;
  }
  if (props.service.preferredAuthType === "cli_login") {
    emit("connect-cli", props.service.provider);
    return;
  }
  showKeyInput.value = true;
}

function onPrimaryConnect(): void {
  emitConnect();
}

function onRenew(): void {
  emitConnect();
}

function onSwitchAuth(): void {
  const alternate = props.service.authTypes.find(
    type => type !== props.service.preferredAuthType
  );
  if (alternate === "oauth2") {
    emit("connect-oauth", props.service.provider);
    return;
  }
  if (alternate === "cli_login") {
    emit("connect-cli", props.service.provider);
    return;
  }
  showKeyInput.value = true;
}

function onSaveKey(payload: { apiKey: string; clientId?: string }): void {
  emit("connect-static", { provider: props.service.provider, ...payload });
  showKeyInput.value = false;
}
</script>

<style scoped>
.mcp-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-raised);
}

.mcp-card--target {
  border-color: var(--brand-700);
  box-shadow:
    var(--shadow-raised),
    0 0 0 2px var(--brand-700);
}

.mcp-card__head {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
}

.mcp-card__brand {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
  min-width: 0;
}

.mcp-card__icon {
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

.mcp-card__titles {
  min-width: 0;
}

.mcp-card__name {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.mcp-card__desc {
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mcp-card__caps {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}

.mcp-card__cap {
  padding: 3px 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.mcp-card__cap-count {
  margin-left: 4px;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.mcp-card__cap--more {
  color: var(--text-tertiary-ink);
}

.mcp-card__empty,
.mcp-card__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.mcp-card__hint--warn {
  color: var(--color-warning-ink);
}

.mcp-card__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.mcp-card__detail {
  padding: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  cursor: pointer;
  background: none;
  border: none;
}

.mcp-card__detail:hover {
  color: var(--brand-700);
}

.mcp-card__verify {
  padding: var(--space-2) var(--space-3);
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
  overflow-wrap: anywhere;
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.mcp-card__verify--fail {
  color: var(--color-warning-ink);
  background-color: color-mix(
    in srgb,
    var(--color-warning-ink) 10%,
    transparent
  );
}
</style>
