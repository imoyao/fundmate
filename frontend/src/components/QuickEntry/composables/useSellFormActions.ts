import { nextTick, type ComputedRef, type Ref } from "vue";
import type { FormInstance } from "element-plus";
import type { Position } from "@/api/types";
import { defaultSellForm, type SellFormModel } from "../sellFormModel";
import { useInjectedErrorPrefill } from "@/views/asset/investment/manual/manualView/useErrorPrefillFlow";
import { applyErrorPrefillToSell } from "./useErrorPrefillApply";

/**
 * 卖出表单的「账户切换 / 选持仓」动作（#980 从 SellForm 拆出）。
 *
 * 两件事都靠清空 + 重建下拉来保证不串数据：切账户保留 ledger_id、清掉持仓与标的；
 * 选持仓回填标的四件套（symbol/name/market/type）、价格默认取现价（无则成本价），
 * 份额与费用清零后重算费率。
 */
export function useSellFormActions(deps: {
  form: SellFormModel;
  formRef: Ref<FormInstance | undefined>;
  selectedPosition: Ref<Position | null>;
  /** 当前账户下的持仓（选持仓时按 id 回查） */
  accountPositions: ComputedRef<Position[]>;
  qtyTouched: Ref<boolean>;
  showPositionSelect: Ref<boolean>;
  positionSelectKey: Ref<number>;
  resetTradeDate: () => void;
  /** 清账户时把「用户手改标记 + 分布 + 弹窗显隐」一起复位 */
  resetFeeState: () => void;
  /** 只复位「用户手改过费用」标记，允许按规则重算 */
  resetFeeManualFlag: () => void;
  calculateFeeAndRate: () => void;
  /**
   * 重记脏基线（`useFormDirtySnapshot().markFormClean`）。
   *
   * `clearFormData` 把表单整体重置成默认值——**重置不是用户编辑**，重置完必须重记基线，
   * 否则 `isDirty` 立刻为 true：手动记账页一打开（默认账户 watcher 触发清场）就弹
   * 「记账表单已填写，确定放弃吗？」（2026-12-24）。
   */
  markFormClean: () => void;
  /**
   * 外部预填的持仓 id（「套利待办 · 待卖出」那一步，`SellForm` 透传 props）。
   *
   * 放在这里而不是组件里，是为了不把选择动作复制成第二份：预填 = 「替用户点一次
   * 持仓下拉」，必须走同一个 `onPositionSelect`（含价格默认、费率重算、日期复位）。
   */
  prefillPositionId?: () => number | null;
}) {
  const { form, selectedPosition, qtyTouched, showPositionSelect } = deps;

  function clearFormData() {
    qtyTouched.value = false;
    showPositionSelect.value = false;
    nextTick(() => {
      const currentLedgerId = form.ledger_id;
      // 整体重置再恢复 ledger_id：等价于按 key 逐个赋默认值，但不需要
      // `(form as any)[key]` 这种绕类型的写法（Object.assign 同样只覆盖自有可枚举字段）。
      Object.assign(form, defaultSellForm());
      form.ledger_id = currentLedgerId;
      form.positionId = null;

      selectedPosition.value = null;
      deps.resetFeeState();
      deps.resetTradeDate();

      deps.positionSelectKey.value++;
      deps.formRef.value?.clearValidate();
      showPositionSelect.value = true;
      // 重置动作跑完再记基线：记在前面会把「重置前的值」当成基线（#1853 同款顺序坑），
      // 于是清场本身被判成「用户改了东西」——手动记账页一打开就是脏的（2026-12-24）。
      deps.markFormClean();
    });
  }

  function onAccountChange() {
    // 直接调用 clearFormData，它内部会保存并恢复 ledger_id
    clearFormData();
  }

  function onPositionSelect(positionId: number) {
    const pos = deps.accountPositions.value.find(p => p.id === positionId);
    if (!pos) return;
    selectedPosition.value = pos;
    form.symbol = pos.symbol;
    form.name = pos.name ?? "";
    form.market = pos.market;
    form.type = pos.type;
    form.currency = pos.currency;
    form.price = pos.current_price ?? pos.avg_price;
    form.quantity = undefined;
    qtyTouched.value = false;
    form.fee = 0;
    deps.resetFeeManualFlag();
    deps.resetTradeDate();
    deps.calculateFeeAndRate();
    // 股票价格区间由 useSecurityPriceRange 随持仓/交易日自动刷新（#948 统一约束）
  }

  /** 已应用的预填 id：只应用一次，避免用户清空选择后被列表刷新重新选中 */
  let appliedPrefill: number | null = null;

  /**
   * 应用外部预填（持仓列表到了才落，列表异步）。
   *
   * 调用方在 `fetchPositionsByAccount()` 之后调一次即可；`accountPositions` 为空时
   * 直接返回、不消耗 id——「拿不到输入」不算应用过，下次列表到了还能补上。
   */
  /** 错误行补录快照（凭空补一笔，无需持仓 id）——与持仓预填互斥，优先前者 */
  const errorPrefill = useInjectedErrorPrefill();
  let errorApplied = false;

  function applyPrefill(): void {
    const injected = errorPrefill?.value;
    if (injected && !errorApplied) {
      errorApplied = true;
      applyErrorPrefillToSell(form, injected);
      return;
    }
    const id = deps.prefillPositionId?.() ?? null;
    if (!id || id === appliedPrefill) return;
    if (!deps.accountPositions.value.some(p => p.id === id)) return;
    appliedPrefill = id;
    onPositionSelect(id);
  }

  return { clearFormData, onAccountChange, onPositionSelect, applyPrefill };
}
