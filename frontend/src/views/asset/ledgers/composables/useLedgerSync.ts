// 账户详情页「数据同步」的取数与动作（2026-12-07 从 LedgerSyncCard 拆出）。
//
// ## 为什么抽成 composable
//
// 同步区块的形态变了：原来是一整张卡（独立 SectionHeader + CardBlock，占一屏），
// 现在收进「账本概览」卡内的一条对照条（`LedgerSyncStrip`）。形态一变，模板就该换；
// 但取数、轮询、错误分类、跳转参数这些**与形态无关**的逻辑不该跟着复制一遍——
// 复制就有第二份「同步失败怎么判断」的可能。故逻辑留在这里，模板只管排布。
//
// ## 只读契约（D140，未变）
//
// 「立即同步」跑的是**对账**（后端 `wrote=false`）：只读上游、在同步记录上留一条
// 「上游这么说」的声明，不改本账本的流水与持仓。写数据仍然必须走「同步流水」
// → 勾选 → 提交。

import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { fetchLedgerSync, type McpLedgerSync } from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { isMcpAuthError } from "@/views/mcp-connections/mcpServices";
import {
  SyncTaskError,
  useMcpSyncTask
} from "@/views/asset/investment/mcp-reconcile/useMcpSyncTask";
import { entryToQuery } from "@/views/asset/investment/mcpSyncEntry";
import {
  buildSyncMetrics,
  changeTextOf,
  formatSyncMoment,
  splitCapabilities
} from "../ledgerSyncModel";

export function useLedgerSync(ledgerId: () => number | null) {
  const router = useRouter();
  const data = ref<McpLedgerSync | null>(null);
  const running = ref(false);
  const errorText = ref("");
  const authFailed = ref(false);

  /** 已绑定才有 provider / 上游账户 id；未绑定时任何同步按钮都无从下手 */
  const bound = computed(() => data.value?.bound === true);
  const statement = computed(() => data.value?.statement ?? null);
  const metrics = computed(() => buildSyncMetrics(statement.value));
  const caps = computed(() =>
    splitCapabilities(data.value?.capabilities ?? [])
  );
  const lastSyncText = computed(() => {
    const at = statement.value?.as_of ?? null;
    return at ? formatSyncMoment(at) : "还没有同步过";
  });
  const changeText = computed(() => changeTextOf(data.value?.change ?? null));

  const { run, stop } = useMcpSyncTask(() => data.value?.link?.provider ?? "");

  async function load(): Promise<void> {
    if (!ledgerId()) {
      data.value = null;
      return;
    }
    try {
      data.value = (await fetchLedgerSync(ledgerId() as number)).data;
    } catch {
      // 概况是旁路信息：取不到就整块不渲染，不在账本页弹错（账本本身可能仍然正常）
      data.value = null;
    }
  }

  async function syncNow(): Promise<void> {
    const target = data.value;
    const link = target?.link;
    if (!target || !link || running.value) return;
    running.value = true;
    errorText.value = "";
    authFailed.value = false;
    try {
      const result = await run({
        accounts: [{ group: link.group, id: link.upstream_account_id }],
        ledger_id: target.ledger.id
      });
      await load();
      // 低置信不是失败：上游与本地差异大（多发生在首次同步或绑错账本），
      // 提示去看对账结果，而不是用绿色成功把人骗过去
      if (result.confidence === "low") {
        ElMessage.warning("已同步，但上下游差异较大，建议查看对账结果");
      } else {
        ElMessage.success("已同步上游账户汇总");
      }
    } catch (error) {
      if (error instanceof SyncTaskError && error.kind === "cancelled") return;
      authFailed.value = isMcpAuthError(error);
      errorText.value = authFailed.value
        ? "连接授权已失效，需要重新授权后再同步。"
        : errorMessageOf(error) || "同步失败，请稍后重试";
    } finally {
      running.value = false;
    }
  }

  /** 把同一组参数带给对账页 / 流水页，避免用户在新页面重选账户与账本 */
  function queryOf(): Record<string, string> | null {
    const current = data.value;
    const link = current?.link;
    if (!current || !link) return null;
    return entryToQuery({
      provider: link.provider,
      account: { group: link.group, id: link.upstream_account_id },
      accountName: "",
      ledgerId: current.ledger.id
    });
  }

  function goReconcile(): void {
    const query = queryOf();
    if (query) void router.push({ path: "/investment/mcp-reconcile", query });
  }

  function goImport(): void {
    const query = queryOf();
    if (query) void router.push({ path: "/investment/mcp-import", query });
  }

  function goConnections(): void {
    void router.push("/settings/mcp-connections");
  }

  onMounted(load);
  watch(ledgerId, load);
  // 离开就停轮询：任务在后端继续，结果不会丢（同对账页的处理）
  onBeforeUnmount(stop);

  return {
    data,
    bound,
    statement,
    metrics,
    caps,
    lastSyncText,
    changeText,
    running,
    errorText,
    authFailed,
    load,
    syncNow,
    goReconcile,
    goImport,
    goConnections
  };
}
