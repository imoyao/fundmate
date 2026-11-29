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
            :verify="verifyState(item.provider)"
            :now-ms="nowMs"
            :auth-expired="isAuthExpired(item.provider)"
            :reconcile-count="linksOf(item.provider).length"
            @open-detail="openDetail"
            @reconcile="onReconcile"
            @connect-oauth="connectOAuth"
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
      @verify="onVerify"
      @reconcile="onReconcile"
      @disconnect="disconnect"
      @unbind="onUnbind"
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
import { useMcpConnections } from "./useMcpConnections";
import type { McpProviderLink } from "@/api/mcp";
import { ElMessage } from "element-plus";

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
  consumeRedirectNotice,
  connectOAuth,
  connectStatic,
  disconnect,
  verify,
  verifyState,
  linksOf,
  linksLoadingOf,
  loadLinks,
  unbindLink,
  isAuthExpired,
  setAuthExpired,
  clearNotice
} = useMcpConnections();

function onConnectStatic(payload: { provider: string; apiKey: string }): void {
  void connectStatic(payload.provider, payload.apiKey);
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
  // 绑定表是纯本地读，开销可忽略；每次打开都刷新，避免解绑后抽屉里还是旧数据
  void loadLinks(provider);
}

/** 解绑（#3322）：对账差异可疑时，用户要能就地撤销错误绑定 */
function onUnbind(provider: string, group: string, id: string): void {
  void unbindLink(provider, group, id);
}

/** 去对账（#3328）：不再开「选类型 → 选账户 → 选账本」三层弹窗，直接进对账页。
 *
 * 带 link 就只对这一个账户；不带 link 时，只有「恰好一个绑定」才敢直跳 ——
 * 多绑定时猜错就是对错账户，所以退回抽屉让用户点具体那一条。 */
function onReconcile(provider: string, link?: McpProviderLink): void {
  const links = linksOf(provider);
  const chosen = link ?? (links.length === 1 ? links[0] : null);
  const ledgerId = chosen?.ledger_id ?? 0;
  if (!chosen || !ledgerId) {
    openDetail(provider);
    ElMessage.info(
      links.length
        ? "这个服务有多个已绑定的账户，请在下方选中要对账的那一个"
        : "这个服务还没有绑定账本：先完成一次绑定，再回来对账"
    );
    return;
  }
  void router.push({
    path: "/investment/mcp-reconcile",
    query: {
      provider,
      group: chosen.group,
      account: chosen.upstream_account_id,
      ledger: String(ledgerId)
    }
  });
}

onMounted(() => {
  registerTag();
  consumeRedirectNotice();
  void load();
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
