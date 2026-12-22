/**
 * 手动记账页的三个独立 watch + 挂载加载（原在 manual/index.vue 内联，
 * 错误行补录接线后逼近 400 行门禁，按项目约定抽 composable 腾体量）。
 *
 * 三段互不依赖，只是原本挨着：① 账户首次选中时恢复待办卡指定的操作类型；
 * ② 非卖出/转换时清空可卖账户（避免列表过期）；③ 开始填下一笔时收起成功回执。
 */
import { onMounted, watch, type Ref } from "vue";

export function pickPrefillLedgerId(
  ledgers: Array<{ id: number }>,
  prefillId: number | null,
  selectedId: number | null
): number | null {
  if (prefillId == null || selectedId != null) return null;
  return ledgers.some(l => l.id === prefillId) ? prefillId : null;
}

export function useManualPageWatchers(deps: {
  selectedLedgerId: Ref<number | null>;
  ledgers: Ref<Array<{ id: number }>>;
  prefillLedgerId: Ref<number | null>;
  stockOpTypeRaw: Ref<string>;
  fundOpTypeRaw: Ref<string>;
  prefillOp: Ref<"transfer" | "sell" | null>;
  stockOpType: Ref<string>;
  fundOpType: Ref<string>;
  isSellLike: Ref<boolean>;
  sellableLedgerIds: Ref<number[]>;
  previewPayload: Ref<unknown>;
  justSaved: Ref<boolean>;
  reloadTodos: () => Promise<void>;
}) {
  watch(deps.selectedLedgerId, (newVal, oldVal) => {
    if (oldVal != null || newVal == null) return;
    // 无条件回「买入」会把待办卡刚点的转托管/卖出覆盖掉（点转场内却出买入表单）
    deps.stockOpTypeRaw.value = deps.prefillOp.value ?? "buy";
    deps.prefillOp.value = null;
    deps.fundOpTypeRaw.value = "subscribe";
  });

  watch(
    [deps.ledgers, deps.prefillLedgerId],
    ([ledgers, prefillId]) => {
      const next = pickPrefillLedgerId(
        ledgers,
        prefillId,
        deps.selectedLedgerId.value
      );
      if (next != null) deps.selectedLedgerId.value = next;
    },
    { immediate: true }
  );

  watch([deps.stockOpType, deps.fundOpType], () => {
    if (!deps.isSellLike.value && deps.fundOpType.value !== "convert") {
      deps.sellableLedgerIds.value = [];
    }
  });

  // 用户一开始填下一笔，回执横条就退场（它只解释「刚才那笔成功了」）
  watch(deps.previewPayload, payload => {
    if (payload) deps.justSaved.value = false;
  });

  onMounted(() => {
    void deps.reloadTodos();
  });
}
