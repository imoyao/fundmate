import { computed, onScopeDispose, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  beginMcpOAuth,
  bindMcpLink,
  connectMcpStaticToken,
  disconnectMcp,
  fetchMcpAccounts,
  fetchMcpLinks,
  fetchMcpTools,
  fetchImaConnectionStatus,
  fetchImaKnowledgeBases,
  listMcpConnections,
  listMcpProviders,
  unbindMcpLink,
  verifyMcpConnection,
  clearImaTargetKb,
  saveImaTargetKb,
  type ImaKnowledgeBase,
  type McpAccountGroup,
  type McpConnection,
  type McpProviderInfo,
  type McpProviderLink,
  type McpToolInfo
} from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import {
  notifyOpenerAndClose,
  reauthorizeViaPopup,
  snapshotOf,
  type ConnectionSnapshot
} from "./oauthPopup";
import {
  isExpired,
  isMcpAuthError,
  MCP_SERVICES,
  oauthStartFailureText,
  registerProviderCatalog,
  serviceName,
  type McpAuthType
} from "./mcpServices";

export type McpNotice = { type: "success" | "error"; text: string };

/** 卡片 / 抽屉共用的服务视图：后端目录为主，静态登记只在接口失败时兜底 */
export type McpServiceView = {
  provider: string;
  name: string;
  description: string;
  iconKey: string;
  authTypes: McpAuthType[];
  preferredAuthType: McpAuthType;
  supportsSync: boolean;
  capabilities: McpProviderInfo["capabilities"];
  actions: McpProviderInfo["actions"];
  connection: McpConnection | null;
};

/** 每张卡片的连接校验状态：null = 没验证过 */
export type McpVerifyState = {
  status: "loading" | "ok" | "fail";
  text: string;
};

/**
 * 连接管理页的状态层。
 *
 * 两条连接方式的唯一分叉只在「怎么拿到凭据」：OAuth 整页跳授权站、回调由后端接；
 * API Key 在本站填、后端加密入库。拿到之后共用同一张凭据表，所以本层不区分后续
 * 的列表 / 断开逻辑。
 *
 * 错误文案固定为人话：上游响应体可能含 token，绝不把 err.message 直接显示出来。
 */
export function useMcpConnections() {
  const route = useRoute();
  const router = useRouter();

  const connections = ref<McpConnection[]>([]);
  /** 应用市场目录（服务级）：失败时保留空值，由静态登记兜底展示 */
  const providers = ref<McpProviderInfo[]>([]);
  const loading = ref(false);
  const pending = ref<string[]>([]);
  const notice = ref<McpNotice | null>(null);
  const verifyStates = ref<Record<string, McpVerifyState | undefined>>({});
  /** 工具目录（S5g）：provider → 已采样工具（后端带能力标注），verify 成功后刷新 */
  const toolCatalogs = ref<Record<string, McpToolInfo[]>>({});
  /**
   * verify / 数据调用报 McpAuthError 的兜底标记（#3303）。
   * 上游可能提前撤销凭据而 expires_at 尚未到点，只靠时间判不出来；
   * 由错误响应把卡片切到 problem 态，重连 / 断开 / 校验成功即清。
   */
  const authExpired = ref<Record<string, boolean>>({});
  function isAuthExpired(provider: string): boolean {
    return authExpired.value[provider] === true;
  }
  function setAuthExpired(provider: string, expired: boolean): void {
    if (isAuthExpired(provider) === expired) return;
    authExpired.value = { ...authExpired.value, [provider]: expired };
  }

  /**
   * 页面心跳钟（毫秒）：每秒推进，喂给卡片的过期/临期判定。
   *
   * WHY：expires_at 是「绝对时刻」，徽章却是 computed——不喂当前时间的话，
   * computed 只在 connection 对象变化时重算，5 分钟寿命的 token 到点后
   * 卡片会一直挂着「已连接」，直到用户手动刷新页面才翻面（#3303）。
   */
  const nowMs = ref(Date.now());
  const heartbeat = window.setInterval(() => {
    nowMs.value = Date.now();
  }, 1000);
  onScopeDispose(() => window.clearInterval(heartbeat));

  const byProvider = computed(
    () => new Map(connections.value.map(item => [item.provider, item]))
  );

  /** 服务清单 = 后端目录（主）+ 静态登记（兜底）+ 该用户的实时连接状态 */
  const services = computed<McpServiceView[]>(() => {
    if (providers.value.length) {
      return providers.value.map(item => ({
        provider: item.provider,
        name: item.name,
        description: item.description,
        iconKey: item.icon_key,
        authTypes: item.auth_types as McpAuthType[],
        preferredAuthType: item.preferred_auth_type as McpAuthType,
        supportsSync: item.supports_sync,
        capabilities: item.capabilities,
        actions: item.actions,
        connection: byProvider.value.get(item.provider) ?? null
      }));
    }
    return MCP_SERVICES.map(service => ({
      provider: service.provider,
      name: service.name,
      description: service.description,
      iconKey: service.provider,
      authTypes: service.staticFallback
        ? ["oauth2", "static_token"]
        : [service.authType],
      preferredAuthType: service.authType,
      supportsSync: service.supportsSync === true,
      capabilities: [],
      actions: [],
      connection: byProvider.value.get(service.provider) ?? null
    }));
  });

  function fail(text: string): void {
    notice.value = { type: "error", text };
  }

  /** 目录读失败不阻断连接管理：静态登记兜底，卡片仍可连接 / 断开 */
  async function loadProviders(): Promise<void> {
    try {
      const response = await listMcpProviders();
      const rows = response.data ?? [];
      providers.value = rows;
      registerProviderCatalog(rows);
    } catch {
      // 保留上一次成功值；首次失败则空数组，由 MCP_SERVICES 兜底
    }
  }

  /** @param silent 静默刷新：只换数据，不翻整页骨架也不弹错（verify 后的状态对齐用） */
  async function load({
    silent = false
  }: { silent?: boolean } = {}): Promise<void> {
    if (!silent) loading.value = true;
    try {
      const [response] = await Promise.all([
        listMcpConnections(),
        loadProviders()
      ]);
      connections.value = response.data ?? [];
      // 已连接的服务顺手拉一次工具目录（缓存读，不发上游请求）：
      // status 位是 active（不是 connected），按旧值筛会导致刷新后清单空白
      void Promise.all(
        connections.value
          .filter(item => item.status === "active")
          .map(item => loadTools(item.provider))
      );
      if (connections.value.some(item => item.provider === "ima")) {
        void loadImaTarget();
      } else {
        imaTarget.value = null;
        imaCandidates.value = null;
      }
    } catch {
      if (!silent) fail("连接列表加载失败，请稍后重试");
    } finally {
      if (!silent) loading.value = false;
    }
  }

  /** 拉工具目录并按 provider 缓存；目录是展示性旁路，失败静默（卡片仍有基础信息） */
  async function loadTools(provider: string): Promise<void> {
    try {
      const response = await fetchMcpTools(provider);
      toolCatalogs.value = {
        ...toolCatalogs.value,
        [provider]: response.data?.tools ?? []
      };
    } catch {
      // 目录读失败不阻断任何主流程：保持旧值（可能为空），下次 verify 再刷
    }
  }

  function toolsOf(provider: string): McpToolInfo[] {
    return toolCatalogs.value[provider] ?? [];
  }

  /**
   * 默认账本（#3315 阶段② / #3322）：provider → 上游账户 ↔ 默认本地账本。
   *
   * 口径（2026-12-15 重设计）：对账不要求事先绑定，绑定只是「上次对账选的账本」
   * 这个默认值；差异大得可疑时，用户可以来这里更换或移除。
   */
  const links = ref<Record<string, McpProviderLink[]>>({});
  const linksLoading = ref<Record<string, boolean>>({});

  async function loadLinks(provider: string): Promise<void> {
    if (!provider) return;
    linksLoading.value = { ...linksLoading.value, [provider]: true };
    try {
      const response = await fetchMcpLinks(provider);
      links.value = {
        ...links.value,
        [provider]: response.data?.links ?? []
      };
    } catch {
      // 绑定是旁路信息：读失败不打断详情抽屉，保持旧值（可能为空）
    } finally {
      linksLoading.value = { ...linksLoading.value, [provider]: false };
    }
  }

  function linksOf(provider: string): McpProviderLink[] {
    return links.value[provider] ?? [];
  }

  function linksLoadingOf(provider: string): boolean {
    return linksLoading.value[provider] === true;
  }

  /**
   * 上游账户清单（绑定表单用）：**按需**读——`promptAccountSelection` 要打上游，
   * 不能因为用户只是点开抽屉看动作就悄悄发一次（token 过期时还会多出一条红字）。
   *
   * ``null`` = 还没读（表单首次展开才触发）；读失败保留上一次成功值并记 error
   * 供表单内联重试，不翻整页 notice。
   */
  const accounts = ref<Record<string, McpAccountGroup[] | undefined>>({});
  const accountsLoading = ref<Record<string, boolean>>({});
  const accountsError = ref<Record<string, string>>({});

  async function loadAccounts(provider: string): Promise<void> {
    if (!provider) return;
    accountsLoading.value = { ...accountsLoading.value, [provider]: true };
    accountsError.value = { ...accountsError.value, [provider]: "" };
    try {
      const response = await fetchMcpAccounts(provider);
      accounts.value = {
        ...accounts.value,
        [provider]: response.data?.groups ?? []
      };
    } catch (error) {
      accountsError.value = {
        ...accountsError.value,
        [provider]: errorMessageOf(error) || "上游账户读取失败，请稍后重试"
      };
    } finally {
      accountsLoading.value = { ...accountsLoading.value, [provider]: false };
    }
  }

  function accountsOf(provider: string): McpAccountGroup[] | null {
    return accounts.value[provider] ?? null;
  }

  function accountsLoadingOf(provider: string): boolean {
    return accountsLoading.value[provider] === true;
  }

  function accountsErrorOf(provider: string): string {
    return accountsError.value[provider] ?? "";
  }

  /**
   * IMA 目标知识库（#4144）：与上游账户清单同范式——候选按需拉、目标存服务端。
   * 每个用户的库名与 ID 不同，前端不写死、不落 localStorage，由用户显式选/改。
   */
  const imaTarget = ref<{ id: string; name: string } | null>(null);
  const imaCandidates = ref<ImaKnowledgeBase[] | null>(null);
  const imaCandidatesLoading = ref(false);
  const imaCandidatesError = ref("");

  async function loadImaTarget(): Promise<void> {
    try {
      const response = await fetchImaConnectionStatus();
      const data = response.data;
      if (!data?.connected || !data.target_knowledge_base_id) {
        imaTarget.value = null;
        return;
      }
      imaTarget.value = {
        id: data.target_knowledge_base_id,
        name: data.target_knowledge_base_name || data.target_knowledge_base_id
      };
      if (imaCandidates.value) {
        imaCandidates.value = imaCandidates.value.map(item => ({
          ...item,
          selected: item.knowledge_base_id === imaTarget.value?.id
        }));
      }
    } catch {
      imaTarget.value = null;
    }
  }

  async function loadImaCandidates(): Promise<void> {
    imaCandidatesLoading.value = true;
    imaCandidatesError.value = "";
    try {
      const response = await fetchImaKnowledgeBases();
      imaCandidates.value = (response.data ?? []).map(item => ({
        ...item,
        selected: item.knowledge_base_id === imaTarget.value?.id
      }));
    } catch (error) {
      imaCandidatesError.value =
        errorMessageOf(error) || "知识库列表读取失败，请稍后重试";
    } finally {
      imaCandidatesLoading.value = false;
    }
  }

  async function saveImaTarget(knowledgeBaseId: string): Promise<boolean> {
    track("ima", true);
    try {
      const response = await saveImaTargetKb(knowledgeBaseId);
      const data = response.data;
      imaTarget.value = data?.target_knowledge_base_id
        ? {
            id: data.target_knowledge_base_id,
            name:
              data.target_knowledge_base_name || data.target_knowledge_base_id
          }
        : null;
      if (imaCandidates.value) {
        imaCandidates.value = imaCandidates.value.map(item => ({
          ...item,
          selected: item.knowledge_base_id === imaTarget.value?.id
        }));
      }
      notice.value = {
        type: "success",
        text: `已将「${imaTarget.value?.name ?? "目标知识库"}」设为 IMA 目标库`
      };
      await load({ silent: true });
      return true;
    } catch (error) {
      notice.value = {
        type: "error",
        text: errorMessageOf(error) || "目标知识库保存失败，请稍后重试"
      };
      return false;
    } finally {
      track("ima", false);
    }
  }

  async function clearImaTarget(): Promise<void> {
    track("ima", true);
    try {
      await clearImaTargetKb();
      imaTarget.value = null;
      if (imaCandidates.value) {
        imaCandidates.value = imaCandidates.value.map(item => ({
          ...item,
          selected: false
        }));
      }
      notice.value = { type: "success", text: "已移除 IMA 目标知识库" };
      await load({ silent: true });
    } catch {
      fail("移除目标知识库失败，请稍后重试");
    } finally {
      track("ima", false);
    }
  }

  /**
   * 保存默认账本：保存「上游账户 → 默认本地账本」并就地刷新默认列表。
   *
   * 返回值只表达成败：去对账的跳转由页面决定（抽屉关闭 + 路由带参），
   * composable 不碰 router。
   */
  async function bindLink(
    provider: string,
    payload: { group: string; upstreamAccountId: string; ledgerId: number }
  ): Promise<{ ok: boolean; ledgerName: string | null }> {
    track(provider, true);
    try {
      const response = await bindMcpLink(provider, {
        group: payload.group,
        upstream_account_id: payload.upstreamAccountId,
        ledger_id: payload.ledgerId
      });
      const ledgerName = response.data?.ledger_name ?? null;
      notice.value = {
        type: "success",
        text: ledgerName
          ? `已设为默认账本「${ledgerName}」`
          : `已设为默认账本 #${payload.ledgerId}`
      };
      await loadLinks(provider);
      return { ok: true, ledgerName };
    } catch (error) {
      notice.value = {
        type: "error",
        text: errorMessageOf(error) || "设置默认账本失败，请稍后重试"
      };
      return { ok: false, ledgerName: null };
    } finally {
      track(provider, false);
    }
  }

  /** 解绑：成功后就地刷新该 provider 的绑定列表（不整页重载） */
  async function unbindLink(
    provider: string,
    group: string,
    upstreamAccountId: string
  ): Promise<void> {
    track(provider, true);
    try {
      await unbindMcpLink(provider, group, upstreamAccountId);
      notice.value = { type: "success", text: "已移除默认账本" };
      await loadLinks(provider);
    } catch {
      fail("移除默认账本失败，请稍后重试");
    } finally {
      track(provider, false);
    }
  }

  /**
   * 深链定位（#1679）：`?provider=wind` 从能力卡 / 账户页的「去连接」进来时，
   * 该卡滚动到视口并高亮一下 —— 用户不用在 4 张卡里自己找刚被点的那张。
   *
   * 只读 query、不改 URL（保留 provider 让用户刷新后仍在同一张卡上）；找不到该卡就
   * 什么都不做（不猜、不报错）。
   */
  const highlightedProvider = ref("");

  function focusRequestedProvider(): void {
    const provider = String(route.query.provider ?? "").trim();
    if (!provider || route.query.mcp_connected === "1") return;
    if (!services.value.some(item => item.provider === provider)) return;
    highlightedProvider.value = provider;
    window.setTimeout(() => {
      const el = document.querySelector(
        `[data-provider="${CSS.escape(provider)}"]`
      );
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 0);
  }

  /** OAuth 回调回跳后的一次性成功提示；读完即清 query，刷新不再重复弹 */
  function consumeRedirectNotice(): void {
    if (route.query.mcp_connected !== "1") return;
    const provider = String(route.query.provider ?? "");
    // 弹窗通道：本页是在授权弹窗里落地 —— 通知主窗口授权完成后自关，
    // 提示由主窗口负责，这里不走整页 notice（关窗前闪一下反而误导）
    if (notifyOpenerAndClose(provider)) return;
    const name = serviceName(provider);
    notice.value = { type: "success", text: `${name}已授权连接` };

    const rest = { ...route.query };
    delete rest.mcp_connected;
    delete rest.provider;
    void router.replace({ path: route.path, query: rest });
  }

  function track(provider: string, on: boolean): void {
    pending.value = on
      ? [...pending.value, provider]
      : pending.value.filter(item => item !== provider);
  }

  /**
   * 浏览器授权：弹窗完成，不离开本页（静默重授权）。
   *
   * 弹窗里还留着上游会话时授权页自动跳回，用户无感；这是续期的主路径 ——
   * 上游 access_token 寿命短、refresh_token 不可用（见 oauthPopup.ts 头注释）。
   * 弹窗被拦截器挡掉时降级为整页跳转（旧行为，回调照旧落回本页）。
   */
  async function connectOAuth(provider: string): Promise<void> {
    const name = serviceName(provider);
    // 发起前抓快照：轮询靠「凭据相比发起前有变化」区分新授权与旧凭据
    const previous = byProvider.value.get(provider);
    const baseline: ConnectionSnapshot | null = previous
      ? snapshotOf(previous)
      : null;
    track(provider, true);
    try {
      const response = await beginMcpOAuth(provider);
      const url = response.data?.authorization_url;
      if (!url) {
        fail("授权地址获取失败，请稍后重试");
        return;
      }
      const result = await reauthorizeViaPopup(url, provider, baseline);
      if (result.ok) {
        setAuthExpired(provider, false);
        notice.value = {
          type: "success",
          text: previous ? `${name}授权已静默恢复` : `${name}已授权连接`
        };
        await load();
        return;
      }
      if (result.reason === "blocked") {
        // 弹窗被拦截：降级为整页跳转，回调后仍会落回本页并提示
        window.location.assign(url);
        return;
      }
      fail(
        result.reason === "timeout"
          ? `${name}授权等待超时，请重试`
          : `${name}授权未完成，若浏览器拦截了弹窗请允许弹出后重试`
      );
      await load();
    } catch (error) {
      const backendMessage = (
        error as { response?: { data?: { message?: string } } }
      )?.response?.data?.message;
      fail(oauthStartFailureText(name, backendMessage));
    } finally {
      track(provider, false);
    }
  }

  /** 静态 API Key：前端只负责递交给后端，不留存、不回显 */
  async function connectStatic(
    provider: string,
    apiKey: string,
    clientId?: string
  ): Promise<void> {
    track(provider, true);
    try {
      await connectMcpStaticToken({
        provider,
        api_key: apiKey,
        ...(clientId ? { client_id: clientId } : {})
      });
      setAuthExpired(provider, false);
      notice.value = { type: "success", text: "API Key 已保存" };
      await load();
    } catch {
      fail("保存失败，请检查 API Key 后重试");
    } finally {
      track(provider, false);
    }
  }

  async function disconnect(provider: string): Promise<void> {
    track(provider, true);
    try {
      await disconnectMcp(provider);
      setAuthExpired(provider, false);
      notice.value = { type: "success", text: "已断开连接" };
      await load();
    } catch {
      fail("断开失败，请稍后重试");
    } finally {
      track(provider, false);
    }
  }

  /**
   * 连接校验：向上游握手并拉工具清单 —— 「连接之后能干什么」的直接回答。
   * 过期 / Key 失效在这一步变成明确文案（后端 4xx message 可读，拦截器只覆盖 5xx）。
   */
  async function verify(provider: string): Promise<void> {
    setVerifyState(provider, { status: "loading", text: "" });
    try {
      const response = await verifyMcpConnection(provider);
      const data = response.data;
      const service = services.value.find(item => item.provider === provider);
      const labelOf = (toolName: string): string =>
        service?.actions.find(
          action =>
            action.action_key === toolName || action.tool_name === toolName
        )?.name ?? toolName;
      const names = data.tools
        .slice(0, 6)
        .map(tool => labelOf(tool.name))
        .join("、");
      const more = data.tool_count > 6 ? ` 等 ${data.tool_count} 个` : "";
      setAuthExpired(provider, false);
      setVerifyState(provider, {
        status: "ok",
        text:
          data.kind === "ima_knowledge"
            ? `连接可用，账号下可见 ${data.tool_count} 个知识库${
                data.target_knowledge_base_id
                  ? "（已选目标库）"
                  : "，请在连接详情中选择目标库"
              }`
            : `连接可用，上游提供 ${data.tool_count} 个工具：${names}${more}`
      });
      // verify 顺手刷新目录（后端此刻刚对齐过库）：
      // 工具目录与动作定义表的 sampled 标记都要跟着更新
      await loadTools(provider);
      await loadProviders();
      // 验证会走 resolve_token：access_token 过期时后端已自动续期并**写回库**，
      // 这里不重拉列表的话，页面仍拿着旧的 expires_at 显示「已过期」，
      // 与刚才那句「连接可用」自相矛盾。静默刷新，别把整页翻回骨架屏。
      await load({ silent: true });
    } catch (error) {
      const backendMessage =
        (
          error as {
            response?: { data?: { message?: string } };
          }
        )?.response?.data?.message || "验证失败，请稍后重试";
      // 后端对「凭据过期」的模板文案是「…请更新 Token」——对 API Key 型成立，
      // 但对浏览器授权 / 扫码登录型是死胡同：用户手里没有 Token 可更新，正确动作是
      // 点「重新授权」/「重新扫码」。4xx 授权错误（含上游提前撤销、expires_at
      // 尚未到点）与本地 expires_at 已过都切到同一卡片态与文案。
      const connection = byProvider.value.get(provider);
      const authType = connection?.auth_type;
      const interactiveAuth = authType === "oauth2" || authType === "cli_login";
      const authFailure = interactiveAuth && isMcpAuthError(error);
      if (authFailure) setAuthExpired(provider, true);
      const expired =
        authFailure || (interactiveAuth && isExpired(connection?.expires_at));
      const text = expired
        ? authType === "cli_login"
          ? `${serviceName(provider)}登录已过期，点「重新扫码」即可恢复连接`
          : `${serviceName(provider)}授权已过期，点「重新授权」即可恢复连接`
        : backendMessage;
      setVerifyState(provider, { status: "fail", text });
    }
  }

  function setVerifyState(provider: string, state: McpVerifyState): void {
    verifyStates.value = { ...verifyStates.value, [provider]: state };
  }

  function verifyState(provider: string): McpVerifyState | null {
    return verifyStates.value[provider] ?? null;
  }

  return {
    services,
    highlightedProvider,
    focusRequestedProvider,
    providers,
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
    toolsOf,
    loadLinks,
    linksOf,
    linksLoadingOf,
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
    clearNotice: () => {
      notice.value = null;
    }
  };
}
