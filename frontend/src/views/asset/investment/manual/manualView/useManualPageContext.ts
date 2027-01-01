/**
 * 手动记账页头右上角的上下文文本（原在 manual/index.vue 内联，
 * 错误行补录接线进页面后逼近 400 行门禁，按项目约定抽 composable 腾体量）。
 *
 * 空串 = 还没选账户，页头据此不显示上下文。
 * 操作中文名与操作切换栏同源（后端操作目录的 `label`，M29/P3），不再查前端映射表。
 */
import type { Ref } from "vue";
import { computed } from "vue";
import type { LedgerItem } from "@/api/ledger";
import { opLabelOf, type OpCatalogItem } from "./manualEntryModel";

export function useManualPageContext(deps: {
  selectedLedgerId: Ref<number | null>;
  ledgers: Ref<LedgerItem[]>;
  /** 当前账户组的操作目录（后端下发；拿不到时操作名退化为原始码） */
  operations: Ref<readonly OpCatalogItem[]>;
  opCode: Ref<string | null>;
}) {
  return computed(() => {
    const id = deps.selectedLedgerId.value;
    if (!id) return "";
    const ledger = deps.ledgers.value.find(l => l.id === id);
    const op = opLabelOf(deps.operations.value, deps.opCode.value);
    return `${ledger?.name ?? ""} · ${op}`;
  });
}
