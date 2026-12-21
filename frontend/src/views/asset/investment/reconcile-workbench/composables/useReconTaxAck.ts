/**
 * 红利税「确认无需记账」的写操作与状态（从 ReconItemAction.vue 抽出，过 400 行门禁）。
 *
 * 判据沿用原组件：红利税派息时法定暂不扣缴，只有「已卖出、持股不足一年、仍没配上税」
 * 才落到这里。确认不记 0 元流水（0 元是「无需纳税」不是「交了 0 元」）。
 */
import { computed, ref, type ComputedRef } from "vue";
import { ElMessage } from "element-plus";
import { ackDividendTax } from "@/api/reconciliation";
import type { DividendTaxPendingItem } from "@/api/reconciliation";

export function useReconTaxAck(
  taxRow: ComputedRef<DividendTaxPendingItem | undefined>,
  onDone: () => void
) {
  const taxPending = computed(() => taxRow.value?.status === "待核对");
  const taxVisible = ref(false);
  const taxAcking = ref(false);

  async function ackTax(): Promise<void> {
    const row = taxRow.value;
    if (!row?.dividend_on) return;
    taxAcking.value = true;
    try {
      await ackDividendTax({
        symbol: row.symbol,
        account_name: row.account_name,
        dividend_on: row.dividend_on,
        reason: "确认无需记账"
      });
      ElMessage.success("已确认这笔无需记账");
      onDone();
    } catch (e) {
      const err = e as { response?: { data?: { message?: string } } };
      ElMessage.error(err?.response?.data?.message || "确认失败，请稍后重试");
    } finally {
      taxAcking.value = false;
    }
  }

  return { taxPending, taxVisible, taxAcking, ackTax };
}
