<!--
  数据连接页（MCP 连接管理）：应用市场式两层信息。

  路由 `/settings/mcp-connections` 是 OAuth 回调成功后的固定回跳地址（后端
  `_success_redirect` 默认值），所以这个路径不能改；页面从 query 读一次性成功提示。

  与 /profile 同族：hidden 路由不进侧边栏，从导航栏头像菜单进入；页签由组件自登记。
  卡片只展示能力 + 连接入口；动作清单 / 验证 / 同步 / 断开在详情抽屉里。
-->
<template>
  <div class="mcp-page">
    <PageHeaderBar
      title="数据连接"
      subtitle="连接第三方投资服务，查看它能提供的数据能力。"
    />

    <div class="mcp-shell">
      <el-alert
        v-if="notice"
        class="mcp-notice"
        :type="notice.type"
        :title="notice.text"
        show-icon
        closable
        @close="clearNotice"
      />

      <section class="mcp-section">
        <SectionHeader
          title="可连接的服务"
          info="只展示系统已登记的服务。为保证账户安全，这里不接受自行填写服务地址。"
        />
        <div v-loading="loading" class="mcp-grid">
          <ServiceCard
            v-for="item in services"
            :key="item.provider"
            :service="item"
            :pending="pending.includes(item.provider)"
            :highlighted="highlightedProvider === item.provider"
            :verify="verifyState(item.provider)"
            :now-ms="nowMs"
            :auth-expired="isAuthExpired(item.provider)"
            @open-detail="openDetail"
            @reconcile="onReconcile"
            @connect-oauth="connectOAuth"
            @connect-cli="openCliLogin"
            @connect-static="onConnectStatic"
          />
        </div>
      </section>

      <p class="mcp-footnote">
        凭据按用户隔离、加密保存；可以在任何时候断开。断开不会删除你在第三方服务里的账户。
      </p>
    </div>

    <ProviderDetailDrawer
      v-model:visible="detailVisible"
      :service="detailService"
      :pending="detailProvider ? pending.includes(detailProvider) : false"
      :verify="detailProvider ? verifyState(detailProvider) : null"
      :now-ms="nowMs"
      :auth-expired="detailProvider ? isAuthExpired(detailProvider) : false"
      :links="detailProvider ? linksOf(detailProvider) : []"
      :links-loading="detailProvider ? linksLoadingOf(detailProvider) : false"
      :accounts="detailProvider ? accountsOf(detailProvider) : null"
      :accounts-loading="
        detailProvider ? accountsLoadingOf(detailProvider) : false
      "
      :accounts-error="detailProvider ? accountsErrorOf(detailProvider) : ''"
      :ledgers="ledgers"
      :ledgers-loading="ledgersLoading"
      :ledgers-error="ledgersError"
      :ima-target="imaTarget"
      :ima-candidates="imaCandidates"
      :ima-candidates-loading="imaCandidatesLoading"
      :ima-candidates-error="imaCandidatesError"
      @verify="onVerify"
      @reconcile="onReconcile"
      @bind="onBind"
      @load-accounts="onLoadAccounts"
      @load-ledgers="reloadLedgers"
      @disconnect="disconnect"
      @unbind="onUnbind"
      @load-ima-candidates="loadImaCandidates"
      @save-ima-target="saveImaTarget"
      @clear-ima-target="clearImaTarget"
    />

    <CliLoginDialog
      v-model:visible="cliVisible"
      :provider="cliProvider"
      :service-name="cliServiceName"
      @connected="onCliConnected"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import ProviderDetailDrawer from "./components/ProviderDetailDrawer.vue";
import ServiceCard from "./components/ServiceCard.vue";
import CliLoginDialog from "./components/CliLoginDialog.vue";
import type { McpBindPayload } from "./bindingTypes";
import { useLedgerOptions } from "@/composables/useLedgerOptions";
import { useMcpConnections } from "./useMcpConnections";
import type { McpProviderLink } from "@/api/mcp";

defineOptions({ name: "McpConnections" });

// hidden 路由不进侧边栏，页签只能靠组件自登记（同 /profile 的处理）
const route = useRoute();
const router = useRouter();
const registerTag = () => {
  useMultiTagsStoreHook().handleTags("push", {
    path: route.path,
    name: route.name as string,
    meta: {
      title: route.meta.title || "数据连接",
      ...(route.meta as Record<string, unknown>)
    }
  });
};

const {
  services,
  loading,
  pending,
  notice,
  nowMs,
  load,
  highlightedProvider,
  focusRequestedProvider,
  consumeRedirectNotice,
  connectOAuth,
  connectStatic,
  disconnect,
  verify,
  verifyState,
  linksOf,
  linksLoadingOf,
  loadLinks,
  loadAccounts,
  accountsOf,
  accountsLoadingOf,
  accountsErrorOf,
  bindLink,
  unbindLink,
  imaTarget,
  imaCandidates,
  imaCandidatesLoading,
  imaCandidatesError,
  loadImaCandidates,
  saveImaTarget,
  clearImaTarget,
  isAuthExpired,
  setAuthExpired,
  clearNotice
} = useMcpConnections();

const {
  ledgers,
  loading: ledgersLoading,
  error: ledgersError,
  load: loadLedgers
} = useLedgerOptions();

function reloadLedgers(): void {
  void loadLedgers(true);
}

function onConnectStatic(payload: {
  provider: string;
  apiKey: string;
  clientId?: string;
}): void {
  void connectStatic(payload.provider, payload.apiKey, payload.clientId);
}

/** 扫码登录弹窗：一张卡同一时刻只开一个会话，关闭 / 卸载停表在弹窗内收口 */
const cliVisible = ref(false);
const cliProvider = ref("");
const cliServiceName = computed(
  () =>
    services.value.find(item => item.provider === cliProvider.value)?.name ??
    "该服务"
);

function openCliLogin(provider: string): void {
  cliProvider.value = provider;
  cliVisible.value = true;
}

async function onCliConnected(provider: string): Promise<void> {
  const name =
    services.value.find(item => item.provider === provider)?.name ?? "该服务";
  setAuthExpired(provider, false);
  notice.value = { type: "success", text: `${name}已扫码登录` };
  await load({ silent: true });
}

function onVerify(provider: string): void {
  void verify(provider);
}

/** 详情抽屉：卡片和抽屉共用同一份 services，状态不会各算各的 */
const detailVisible = ref(false);
const detailProvider = ref("");
const detailService = computed(
  () =>
    services.value.find(item => item.provider === detailProvider.value) ?? null
);

function openDetail(provider: string): void {
  detailProvider.value = provider;
  detailVisible.value = true;
  // 默认账本与账本清单是纯本地读，开销可忽略；每次打开都刷新，避免移除后抽屉里还是旧数据
  void loadLinks(provider);
  void loadLedgers();
}

function onLoadAccounts(provider: string): void {
  void loadAccounts(provider);
}

/** 解绑（#3322）：对账差异可疑时，用户要能就地撤销错误绑定 */
function onUnbind(provider: string, group: string, id: string): void {
  void unbindLink(provider, group, id);
}

/** 上游账户显示名（已读到清单时补进对账页 query，页头不用再回查）；未读为空串 */
function accountNameOf(provider: string, group: string, id: string): string {
  for (const item of accountsOf(provider) ?? []) {
    if (item.group !== group) continue;
    const found = item.accounts.find(account => account.id === id);
    if (found?.name) return found.name;
  }
  return "";
}

/** 绑定 / 换绑成功即关抽屉并对该账户发起对账：选账户 → 选账本 → 看差异一步到位 */
async function onBind(
  provider: string,
  payload: McpBindPayload
): Promise<void> {
  const result = await bindLink(provider, {
    group: payload.group,
    upstreamAccountId: payload.upstreamAccountId,
    ledgerId: payload.ledgerId
  });
  if (!result.ok) return;
  detailVisible.value = false;
  void router.push({
    path: "/investment/mcp-reconcile",
    query: {
      provider,
      group: payload.group,
      account: payload.upstreamAccountId,
      ledger: String(payload.ledgerId),
      name: payload.accountName
    }
  });
}

/** 去对账（2026-12-15 重设计）：对账不依赖默认账本，任何已连接服务都能直接进。
 *
 * 带 link = 直接对这一个账户的默认账本；不带 link 时，唯一默认账本直接按它开始
 * （省一步选择），否则只带 provider 进对账页，由页内选择上游账户与本地账本。 */
function onReconcile(provider: string, link?: McpProviderLink): void {
  const links = linksOf(provider);
  const chosen = link ?? (links.length === 1 ? links[0] : null);
  const ledgerId = chosen?.ledger_id ?? 0;
  if (!chosen || !ledgerId) {
    void router.push({
      path: "/investment/mcp-reconcile",
      query: { provider }
    });
    return;
  }
  const name = accountNameOf(
    provider,
    chosen.group,
    chosen.upstream_account_id
  );
  void router.push({
    path: "/investment/mcp-reconcile",
    query: {
      provider,
      group: chosen.group,
      account: chosen.upstream_account_id,
      ledger: String(ledgerId),
      ...(name ? { name } : {})
    }
  });
}

onMounted(async () => {
  registerTag();
  consumeRedirectNotice();
  await load();
  focusRequestedProvider(); // 深链 ?provider=：滚到该卡并高亮（#1679）
});
onActivated(registerTag);
</script>

<style scoped>
.mcp-page {
  min-height: 100%;
  padding: var(--space-5);
  background-color: var(--bg-page);
}

.mcp-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
  max-width: 900px;
  margin: var(--space-5) auto 0;
}

.mcp-notice {
  border-radius: 12px;
}

.mcp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: var(--space-4);
}

.mcp-footnote {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
