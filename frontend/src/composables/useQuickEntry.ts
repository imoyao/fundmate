import { ref, type Ref } from "vue";
import { getLedgers, type LedgerListItem } from "@/api/ledger";
import { emitter } from "@/utils/mitt";

/**
 * 快捷录入的三个表单组件（BuyForm / SellForm / DividendForm）对外暴露的通道。
 *
 * 它们都 `defineExpose({ handleSubmit, resetForm, isDirty })`；这里只声明父层用得到的
 * 两个。`isDirty` 由各自的宿主（TransactionDrawer / 手工录入页）从
 * `InstanceType<typeof XxxForm>` 读，不走这条通道，故不在此声明。
 */
export interface QuickEntryFormExposed {
  handleSubmit: () => Promise<void>;
  resetForm: () => void;
}

/**
 * 提交通道只有这四个。
 *
 * `bond_redeem` 与 `dividend` 一样是「单独一条通道」而不是复用 sell：兑付的载荷给
 * `net_amount`（到账净额），卖出的载荷给 `avg_price × quantity`（撮合价）——
 * 混用会把利息与代扣税当成价格差，已实现盈亏静默失真。
 * 其余操作类型（转换 / 转托管）自带提交按钮，不走本通道。
 */
export type QuickEntrySubmitOpType =
  "buy" | "sell" | "dividend" | "bond_redeem";

export function useQuickEntry(opts?: { autoLoad?: boolean }) {
  const ledgers = ref<LedgerListItem[]>([]);
  const loading = ref(false);
  /** 账户列表加载失败（#3857）：失败≠无账户，供选择字段区分「加载失败可重试」与「确实空」 */
  const error = ref(false);

  async function loadLedgers() {
    loading.value = true;
    error.value = false;
    try {
      const res = await getLedgers();
      // 后端信封 { data, message }，http 拦截器已剥到 body，故这里取一层 data
      ledgers.value = res.data ?? [];
    } catch {
      // #3857：失败置错误态，不再静默成空数组（否则被读成「暂无账户」诱导去建重复账户）
      ledgers.value = [];
      error.value = true;
    } finally {
      loading.value = false;
    }
  }

  if (opts?.autoLoad) loadLedgers();

  return { ledgers, loading, error, loadLedgers };
}

export function useQuickEntrySubmit(
  opType: Ref<QuickEntrySubmitOpType>,
  buyFormRef: Ref<QuickEntryFormExposed | undefined>,
  sellFormRef: Ref<QuickEntryFormExposed | undefined>,
  dividendFormRef?: Ref<QuickEntryFormExposed | undefined>,
  bondRedeemFormRef?: Ref<QuickEntryFormExposed | undefined>
) {
  const submitting = ref(false);

  async function handleSubmit() {
    if (submitting.value) return;
    submitting.value = true;
    try {
      if (opType.value === "buy") await buyFormRef.value?.handleSubmit();
      else if (opType.value === "sell") await sellFormRef.value?.handleSubmit();
      else if (opType.value === "dividend")
        await dividendFormRef?.value?.handleSubmit();
      else if (opType.value === "bond_redeem")
        await bondRedeemFormRef?.value?.handleSubmit();
    } finally {
      submitting.value = false;
    }
  }

  function emitRefresh() {
    emitter.emit("refresh-ledger-data");
  }

  function resetForms() {
    buyFormRef.value?.resetForm();
    sellFormRef.value?.resetForm();
    dividendFormRef?.value?.resetForm();
    bondRedeemFormRef?.value?.resetForm();
  }

  return { submitting, handleSubmit, emitRefresh, resetForms };
}
