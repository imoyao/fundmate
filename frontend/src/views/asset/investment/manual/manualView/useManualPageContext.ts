/**
 * 手动记账页头右上角的上下文文本（原在 manual/index.vue 内联，
 * 错误行补录接线进页面后逼近 400 行门禁，按项目约定抽 composable 腾体量）。
 *
 * 空串 = 还没选账户，页头据此不显示上下文。
 */
import type { ComputedRef, Ref } from "vue";
import { computed } from "vue";
import type { LedgerItem } from "@/api/ledger";
import {
  opLabelOf,
  type FundOpType,
  type StockOpType
} from "./manualEntryModel";

export function useManualPageContext(deps: {
  selectedLedgerId: Ref<number | null>;
  ledgers: Ref<LedgerItem[]>;
  currentLedgerType: ComputedRef<string | null>;
  stockOpType: Ref<StockOpType>;
  fundOpType: Ref<FundOpType>;
}) {
  return computed(() => {
    const id = deps.selectedLedgerId.value;
    if (!id) return "";
    const ledger = deps.ledgers.value.find(l => l.id === id);
    const op = opLabelOf(
      deps.currentLedgerType.value,
      deps.stockOpType.value,
      deps.fundOpType.value
    );
    return `${ledger?.name ?? ""} · ${op}`;
  });
}
