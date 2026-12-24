// 对账页入口选择状态机（服务 → 上游账户 → 本地账本）。
//
// 口径（2026-12-15 重设计）：对账不依赖默认账本——上游账户可以自由选任意
// 本地账本比对；若选了不同于默认账本的落点，对账后端会把该账本记为新的默认
// （run_reconcile 内的 bind），界面在提交前说明这件事。默认账本只做预选。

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

export function useReconcilePicker(initialProvider = "") {
  const providers = ref<{ provider: string; name: string }[]>([]);
  const connectionsLoading = ref(false);
  const connectionsError = ref("");
  const pickedProvider = ref("");
  const accounts = ref<McpAccountGroup[] | null>(null);
  const accountsLoading = ref(false);
  const accountsError = ref("");
  const pickedAccountKey = ref("");
  const pickedLedgerId = ref<number | null>(null);
  let accountsSeq = 0;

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

  /** 当前选中账户的默认账本（用于预选与「保存后会改默认」提示） */
  const defaultLedgerOfPicked = computed(
    () => pickedAccount.value?.link ?? null
  );

  /** 选了与默认不同的账本：对账后端会把它记为新的默认账本 */
  const willChangeDefault = computed(() => {
    const bound = defaultLedgerOfPicked.value;
    const chosen = pickedLedgerId.value;
    return bound != null && chosen != null && bound.ledger_id !== chosen;
  });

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
      if (!pickedProvider.value) {
        const wanted = initialProvider;
        if (wanted && providers.value.some(item => item.provider === wanted)) {
          pickedProvider.value = wanted;
        } else if (providers.value.length === 1) {
          pickedProvider.value = providers.value[0].provider;
        }
      }
    } catch (error) {
      connectionsError.value =
        errorMessageOf(error) || "连接列表读取失败，请稍后重试";
    } finally {
      connectionsLoading.value = false;
    }
  }

  /** 读上游账户清单（选服务后触发）；单账户自动选中 */
  async function loadAccounts(): Promise<void> {
    const provider = pickedProvider.value;
    if (!provider) return;
    const seq = ++accountsSeq;
    accountsLoading.value = true;
    accountsError.value = "";
    accounts.value = null;
    pickedAccountKey.value = "";
    pickedLedgerId.value = null;
    try {
      const response = await fetchMcpAccounts(provider);
      if (seq !== accountsSeq) return;
      accounts.value = response.data?.groups ?? [];
      const rows = flatAccounts.value;
      if (rows.length === 1) pickedAccountKey.value = rows[0].key;
    } catch (error) {
      if (seq !== accountsSeq) return;
      accountsError.value =
        errorMessageOf(error) || "上游账户读取失败，请稍后重试";
    } finally {
      if (seq === accountsSeq) accountsLoading.value = false;
    }
  }

  /** 切换上游账户：预选它的默认账本；没有默认且只有一个账本时选该账本 */
  watch(pickedAccountKey, key => {
    const account = flatAccounts.value.find(item => item.key === key);
    const boundId = account?.link?.ledger_id ?? null;
    if (boundId != null) {
      pickedLedgerId.value = boundId;
      return;
    }
    pickedLedgerId.value =
      ledgers.value.length === 1 ? ledgers.value[0].id : null;
  });

  /** 账本清单晚于账户返回时，单账本仍可兜底预选（不覆盖已有选择） */
  watch(ledgers, list => {
    if (!pickedAccountKey.value || pickedLedgerId.value != null) return;
    if (list.length === 1) pickedLedgerId.value = list[0].id;
  });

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
    defaultLedgerOfPicked,
    willChangeDefault,
    loadConnections,
    loadAccounts,
    loadLedgers
  };
}
