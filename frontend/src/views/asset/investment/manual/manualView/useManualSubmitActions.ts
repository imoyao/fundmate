import { useRouter } from "vue-router";
import type { Ref } from "vue";

/**
 * 记账成功后的两种收尾（普通表单 / 转换向导）。
 *
 * 共同点：**都不弹模态框**。收尾这件事以前是「已保存 → 再弹一个框问『继续记录
 * 下一笔 / 返回查看持仓』」，而答案只决定下一屏——一次记账要两次确认，且第一次
 * 点击的答案几乎总是「继续」。现在默认停在「已重置、可继续录入」，出口放在一条
 * 可忽略的回执横条里（见 `ManualSavedReceipt`）。
 */
export function useManualSubmitActions(deps: {
  /** 重拉套利待办（刚记的这笔可能让待办前进一步） */
  reloadTodos: () => void;
  resetForms: () => void;
  resetPreview: () => void;
  justSaved: Ref<boolean>;
  /** 转换向导「再来一笔」：只重置向导，不离开页面 */
  resetConversion: () => void;
  /** 转换结果页默认出口「查看账户详情」需要的当前账户 */
  selectedLedgerId: Ref<number | null>;
}) {
  const router = useRouter();

  function onSubmitSuccess() {
    deps.reloadTodos();
    deps.resetForms();
    deps.resetPreview();
    deps.justSaved.value = true;
  }

  /**
   * 转换结果页的收尾（#2348 第四轮）。
   *
   * 转换页提交后停在回执页（单号 + 三个数 + 确认时间），本身就是完整的收尾；
   * 再弹「交易记录已成功保存！」等于把刚说过的话换个框重说一遍。所以这里按
   * 用户在回执页上明确点的那个出口直接执行，不再追问一次。
   */
  function onConversionDone(action: "again" | "list" | "ledger") {
    if (action === "ledger") {
      // 刚记完的账户是默认落点；缺账户 ID 时退回账户列表，不静默丢掉跳转
      if (deps.selectedLedgerId.value != null) {
        router.push({
          name: "LedgerDetail",
          params: { id: deps.selectedLedgerId.value }
        });
      } else {
        router.push("/asset/ledgers");
      }
      return;
    }
    if (action === "list") {
      router.push("/transactions");
      return;
    }
    deps.resetConversion();
  }

  /** 转托管提交后引导去对账工作台（repair 任务）；收在 composable 里是为了页面行数（#980）。 */
  function onGoReconcile() {
    router.push({ name: "ReconcileWorkbench", query: { task: "repair" } });
  }

  return { onSubmitSuccess, onConversionDone, onGoReconcile };
}
