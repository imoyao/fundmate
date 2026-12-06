import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import { getTransferTodos } from "@/api/positions";
import type {
  PendingTransferItem,
  ReadyToSellItem,
  TransferTodosResponse
} from "@/api/positions";

/**
 * 记账页顶部的「待转托管 / 待卖出」待办（设计见
 * `docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md` §3）。
 *
 * 三件事都不落库，避免多一个会跟账务漂移的真源：
 * - 待办本身：后端实时派生（持仓余额 + 转托管腿 + 证券名录）；
 * - 「本次忽略」：只写 localStorage，是**本地偏好**，不是账务事实——份额变了
 *   （指纹含份数）就自动重新出现，不会把真实待办永久藏起来；
 * - 预填：只把 `position_id` 交给表单，份额/场所/成本全由后端按持仓算。
 *
 * 为什么「申购即开单」不需要单独的建单动作：场外买入落库后待办自然出现，
 * 卡片就是那笔套利的单子；提交成功后 `reloadAfterSubmit()` 会把它推到用户眼前。
 */
const STORAGE_KEY = "fundmate.transfer-todo.dismissed";

function _fingerprint(item: PendingTransferItem): string {
  return `${item.position_id}:${item.quantity}`;
}

function _loadDismissed(): string[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.map(String) : [];
  } catch {
    // localStorage 不可用 / 内容损坏：当成「没忽略过」——宁可多提示一次，不可静默吞掉
    return [];
  }
}

export function useTransferTodo(deps: {
  /** 选中账户（点待办时把账户切到待办所属账户） */
  setLedgerId: (id: number) => void;
  /** 切到「转托管」/「卖出」操作类型 */
  setStockOp: (op: "transfer" | "sell") => void;
}) {
  const todos = ref<TransferTodosResponse | null>(null);
  const loading = ref(false);
  const dismissed = ref<string[]>(_loadDismissed());
  /** 供 VenueTransferForm / SellForm 预填的持仓 id（null = 不预填） */
  const transferPrefillPositionId = ref<number | null>(null);
  const sellPrefillPositionId = ref<number | null>(null);

  const pendingTransfer = computed(() =>
    (todos.value?.pending_transfer ?? []).filter(
      it => !dismissed.value.includes(_fingerprint(it))
    )
  );

  const readyToSell = computed(() => todos.value?.ready_to_sell ?? []);

  async function reload() {
    loading.value = true;
    try {
      const res = await getTransferTodos();
      todos.value = res.data ?? null;
    } catch {
      // 待办是**增强**信息：拉不到不能把记账页搞崩，静默降级成「没有待办」
      todos.value = null;
    } finally {
      loading.value = false;
    }
  }

  /**
   * 提交成功后刷新，并把「刚买的那只 LOF 已记入待转托管」说一句。
   *
   * 这是点 1「申购即开单（零额外动作）」的落点：用户不需要理解「套利单」，
   * 只需要知道「还有一步没完」。只对 `new_buy` 提示——老仓本来就在那儿，不用喊。
   */
  async function reloadAfterSubmit() {
    const before = new Set(pendingTransfer.value.map(it => it.position_id));
    await reload();
    const fresh = pendingTransfer.value.find(
      it => it.reason === "new_buy" && !before.has(it.position_id)
    );
    if (!fresh) return;
    const when = fresh.estimated_ready_date
      ? `预计 ${fresh.estimated_ready_date} 可转场内`
      : "现在就可以转场内";
    ElMessage.info(
      `${fresh.symbol} ${fresh.name ?? ""} ${fresh.quantity} 份已记入待转托管，${when}`
    );
  }

  function dismiss(item: PendingTransferItem) {
    const key = _fingerprint(item);
    if (dismissed.value.includes(key)) return;
    dismissed.value = [...dismissed.value, key];
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(dismissed.value));
    } catch {
      // 存不下就只在本次会话生效（ref 已改），不影响页面可用性
    }
  }

  function startTransfer(item: PendingTransferItem) {
    if (item.ledger_id) deps.setLedgerId(item.ledger_id);
    transferPrefillPositionId.value = item.position_id;
    deps.setStockOp("transfer");
  }

  function startSell(item: ReadyToSellItem) {
    if (item.ledger_id) deps.setLedgerId(item.ledger_id);
    sellPrefillPositionId.value = item.position_id;
    deps.setStockOp("sell");
  }

  return {
    todos,
    loading,
    pendingTransfer,
    readyToSell,
    transferPrefillPositionId,
    sellPrefillPositionId,
    reload,
    reloadAfterSubmit,
    dismiss,
    startTransfer,
    startSell
  };
}
