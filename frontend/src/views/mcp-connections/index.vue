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
            @open-detail="openDetail"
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
      @sync="onSync"
      @disconnect="disconnect"
      @unbind="onUnbind"
    />

    <!-- 数据对账向导（#3304/#3322）：选账户 → 与账本比对 → 差异清单（不写账本） -->
    <SyncDialog
      v-model:visible="syncVisible"
      :provider="syncProvider"
      @auth-error="onAuthError"
      @reconciled="onSyncReconciled"
      @flow-request="onFlowRequest"
    />

    <!-- 流水同步（#3326）：对账只给结论，真写库在这里（预览 → 勾选 → 导入） -->
    <FlowSyncDialog
      v-if="flowTarget"
      v-model:visible="flowVisible"
      :provider="flowTarget.provider"
      :account="flowTarget.account"
      :ledger-id="flowTarget.ledgerId"
      @auth-error="onAuthError"
      @imported="onFlowImported"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { useMultiTagsStoreHook } from "@/store/modules/multiTags";
import PageHeaderBar from "@/components/PageHeaderBar/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import ProviderDetailDrawer from "./components/ProviderDetailDrawer.vue";
import ServiceCard from "./components/ServiceCard.vue";
import FlowSyncDialog from "./components/FlowSyncDialog.vue";
import SyncDialog from "./components/SyncDialog.vue";
import { serviceName } from "./mcpServices";
import type { FlowTarget } from "./mcpFlowTypes";
import { useMcpConnections } from "./useMcpConnections";

defineOptions({ name: "McpConnections" });

// hidden 路由不进侧边栏，页签只能靠组件自登记（同 /profile 的处理）
const route = useRoute();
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

/** 同步向导（#3304）：抽屉点「同步数据」打开弹窗 */
const syncVisible = ref(false);
const syncProvider = ref("");

function onSync(provider: string): void {
  syncProvider.value = provider;
  syncVisible.value = true;
}

/** 数据调用收到 McpAuthError：卡片翻到「重新授权」，不必回列表刷新 */
function onAuthError(provider: string): void {
  setAuthExpired(provider, true);
}

/** 从对账结果跳去写库（#3326）：账户与账本原样带过去，不让用户重选 */
const flowVisible = ref(false);
const flowTarget = ref<(FlowTarget & { provider: string }) | null>(null);

function onFlowRequest(target: FlowTarget): void {
  flowTarget.value = { provider: syncProvider.value, ...target };
  flowVisible.value = true;
}

function onFlowImported(count: number): void {
  // 这次账本真的变了（与对账相反），提示必须说清「已写入」以及写了多少笔
  notice.value = {
    type: "success",
    text: `已导入 ${count} 笔流水到账本，持仓与成本按流水重算`
  };
}

function onSyncReconciled(provider: string): void {
  // 对账只比对、不写账本（后端 wrote=false），本页没有数据要刷新；
  // 提示必须说清「没写入」，否则用户会以为账本已经被更新（旧版就栽在这句话上）
  notice.value = {
    type: "success",
    text: `${serviceName(provider)}对账完成，差异已列出（本次未写入账本）`
  };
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
