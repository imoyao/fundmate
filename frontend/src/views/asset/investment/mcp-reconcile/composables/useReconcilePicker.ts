// 对账页缺入口参数时的选择态状态机（服务 → 上游账户 → 本地账本）。
//
// 单独成 composable：选服务 → 拉上游账户（打上游，带竞态保护）→ 选账本这套
// 异步链路留在 .vue 里会把组件顶过 400 行闸门，也不便单测。

import { computed, onMounted, ref, watch } from "vue";
import {
  fetchMcpAccounts,
  listMcpConnections,
  listMcpProviders,
  type McpAccountGroup
} from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { useLedgerOptions } from "@/composables/useLedgerOptions";
import {
  registerProviderCatalog,
  serviceName
} from "@/views/mcp-connections/mcpServices";
import type { ReconcileEntry } from "@/views/asset/investment/mcpSyncEntry";

/** 账户键 `${group}:${id}`（与后端 links_for 同键） */
export function reconcileAccountKey(group: string, id: string): string {
  return `${group}:${id}`;
}

export function useReconcilePicker() {
  const providers = ref<{ provider: string; name: string }[]>([]);
  const connectionsLoading = ref(false);
  const connectionsError = ref("");
  const pickedProvider = ref("");
  const accounts = ref<McpAccountGroup[] | null>(null);
  const accountsLoading = ref(false);
  const accountsError = ref("");
  let accountsSeq = 0;
  const pickedAccountKey = ref("");
  const pickedLedgerId = ref<number | null>(null);

  const {
    ledgers,
    loading: ledgersLoading,
    error: ledgersError,
    load: loadLedgers
  } = useLedgerOptions();

  const flatAccounts = computed(() =>
    (accounts.value ?? []).flatMap(group =>
      group.accounts.map(account => ({
        key: reconcileAccountKey(group.group, account.id),
        group: group.group,
        id: account.id,
        name: account.name,
        link: account.link ?? null
      }))
    )
  );

  const pickedAccount = computed(
    () =>
      flatAccounts.value.find(item => item.key === pickedAccountKey.value) ??
      null
  );

  const pickedEntry = computed<ReconcileEntry | null>(() => {
    const provider = pickedProvider.value;
    const account = pickedAccount.value;
    const ledgerId = pickedLedgerId.value;
    if (!provider || !account || ledgerId == null) return null;
    return {
      provider,
      account: { group: account.group, id: account.id },
      accountName: account.name || account.id,
      ledgerId
    };
  });

  /** 已连接 + 支持同步的服务（未连接的服务没有账户可对） */
  async function loadConnections(): Promise<void> {
    connectionsLoading.value = true;
    connectionsError.value = "";
    try {
      const [connections, catalog] = await Promise.all([
        listMcpConnections(),
        listMcpProviders()
      ]);
      const rows = catalog.data ?? [];
      registerProviderCatalog(rows);
      const connected = new Set(
        (connections.data ?? [])
          .filter(item => item.status === "active")
          .map(item => item.provider)
      );
      providers.value = rows
        .filter(item => item.supports_sync && connected.has(item.provider))
        .map(item => ({
          provider: item.provider,
          name: item.name || serviceName(item.provider)
        }));
      if (providers.value.length === 1) {
        pickedProvider.value = providers.value[0].provider;
      }
    } catch (error) {
      connectionsError.value =
        errorMessageOf(error) || "连接列表读取失败，请稍后重试";
    } finally {
      connectionsLoading.value = false;
    }
  }

  /** 读上游账户清单（选服务后触发）；选中已绑定账本的账户时带出对应账本 */
  async function loadAccounts(): Promise<void> {
    const provider = pickedProvider.value;
    if (!provider) return;
    const seq = ++accountsSeq;
    accountsLoading.value = true;
    accountsError.value = "";
    accounts.value = null;
    pickedAccountKey.value = "";
    try {
      const response = await fetchMcpAccounts(provider);
      if (seq !== accountsSeq) return;
      accounts.value = response.data?.groups ?? [];
      const rows = flatAccounts.value;
      if (rows.length === 1) {
        pickedAccountKey.value = rows[0].key;
        if (rows[0].link?.ledger_id) {
          pickedLedgerId.value = rows[0].link.ledger_id;
        }
      }
    } catch (error) {
      if (seq !== accountsSeq) return;
      accountsError.value =
        errorMessageOf(error) || "上游账户读取失败，请稍后重试";
    } finally {
      if (seq === accountsSeq) accountsLoading.value = false;
    }
  }

  /** 切换上游账户：有绑定账本且该账本仍在候选里时预选它 */
  watch(pickedAccountKey, key => {
    const account = flatAccounts.value.find(item => item.key === key);
    const boundId = account?.link?.ledger_id;
    if (boundId == null) return;
    if (ledgers.value.some(ledger => ledger.id === boundId)) {
      pickedLedgerId.value = boundId;
    }
  });

  function accountOptionLabel(
    _group: string,
    account: {
      id: string;
      name: string;
      link?: { ledger_name: string | null; ledger_id: number } | null;
    }
  ): string {
    const name = (account.name || "").trim();
    const base =
      name && name !== account.id ? `${name}（${account.id}）` : account.id;
    if (!account.link) return base;
    return `${base} · 已绑 ${account.link.ledger_name || `账本 #${account.link.ledger_id}`}`;
  }

  onMounted(() => {
    void loadConnections();
    void loadLedgers();
  });

  watch(pickedProvider, (provider, previous) => {
    if (!provider || provider === previous) return;
    void loadAccounts();
  });

  return {
    providers,
    connectionsLoading,
    connectionsError,
    pickedProvider,
    accounts,
    accountsLoading,
    accountsError,
    pickedAccountKey,
    pickedLedgerId,
    ledgers,
    ledgersLoading,
    ledgersError,
    pickedEntry,
    loadConnections,
    loadAccounts,
    loadLedgers,
    accountOptionLabel,
    accountKey: reconcileAccountKey
  };
}
