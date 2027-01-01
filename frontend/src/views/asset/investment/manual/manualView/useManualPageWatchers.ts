/**
 * 手动记账页的独立 watch + 挂载加载（原在 manual/index.vue 内联，
 * 错误行补录接线后逼近 400 行门禁，按项目约定抽 composable 腾体量）。
 *
 * 四段互不依赖：① 账户 / 操作目录变化时校正当前操作码；② 账户首次选中时按错误行
 * 预填补选账户；③ 非卖出 / 转换时清空可卖账户（避免列表过期）；
 * ④ 开始填下一笔时收起成功回执。
 */
import { onMounted, watch, type Ref } from "vue";
import { resolveOpCode, type OpCatalogItem } from "./manualEntryModel";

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
  currentLedgerType: Ref<string | null>;
  /** 当前账户组的操作目录（后端下发，异步到达） */
  operations: Ref<readonly OpCatalogItem[]>;
  /** 操作码原始值（走 raw：纠偏不是用户切操作，不弹「放弃已填内容吗」） */
  opCodeRaw: Ref<string | null>;
  isSellLike: Ref<boolean>;
  sellableLedgerIds: Ref<number[]>;
  previewPayload: Ref<unknown>;
  justSaved: Ref<boolean>;
  reloadTodos: () => Promise<void>;
}) {
  // 账户组 / 操作目录变化后校正当前操作码（M29/P3，取代原先的「首选中账户回买入」）：
  // ① 首次选中账户 → 落该账户组默认码（证券 buy / 基金 fund_subscribe）；
  // ② 切换账户（证券 ⇄ 基金）→ 当前码不在可选集时回退默认；
  // ③ 目录异步到达 → 同一函数收敛；目录还没到（空集）时保留现值，
  //    免得把待办卡预填的 transfer / sell 冲掉。
  watch(
    [deps.currentLedgerType, deps.operations],
    ([ledgerType, operations]) => {
      const next = resolveOpCode(ledgerType, operations, deps.opCodeRaw.value);
      if (next !== deps.opCodeRaw.value) deps.opCodeRaw.value = next;
    },
    { immediate: true }
  );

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

  watch(deps.opCodeRaw, () => {
    if (!deps.isSellLike.value && deps.opCodeRaw.value !== "fund_convert") {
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
