import { computed, type Ref } from "vue";
import type { LedgerListItem } from "@/api/ledger";
import {
  dividendModeOf,
  isBondConvertOf,
  isDividendLikeOf,
  isRedeemLikeOf,
  isSellLikeOf,
  isSplitOf,
  submitOpTypeOf,
  type FundOpType,
  type StockOpType,
  type SubmitOpType
} from "./manualEntryModel";

/**
 * 完整记账页的**操作派生层**（从 `index.vue` 搬出）。
 *
 * 页面原本自己持有一组「当前是不是某类操作」的 computed：`isSellLike` /
 * `isDividendLike` / `isSplit` / `dividendMode` / `opTypeComputed` / `tradableLedgers`。
 * 它们全由同三个输入（账户类型 + 两个操作类型）决定，属于「同一份判定的六个切面」，
 * 摊在页面里会让模板分支与提交通道两处各读一遍、各自漂移。
 *
 * 搬出的直接原因：加「债券兑付」时 `index.vue` 从 394 行涨到 415 行，
 * 撞上 `check_vue_size` 的 400 行阈值（只减不增）。按门禁提示「把涨出来的部分拆出去」，
 * 拆的应该是这层派生，而不是把注释删掉凑数。
 */
export function useManualOpDerived(deps: {
  currentLedgerType: Ref<string | null>;
  stockOpType: Ref<StockOpType>;
  fundOpType: Ref<FundOpType>;
  ledgers: Ref<LedgerListItem[]>;
  sellableLedgerIds: Ref<number[]>;
}) {
  const {
    currentLedgerType,
    stockOpType,
    fundOpType,
    ledgers,
    sellableLedgerIds
  } = deps;

  const isSellLike = computed(() =>
    isSellLikeOf(currentLedgerType.value, stockOpType.value, fundOpType.value)
  );

  /** 债券兑付：只走证券账户，且**不**归入卖出类（不查撮合区间、不列可卖账户） */
  const isRedeemLike = computed(() =>
    isRedeemLikeOf(currentLedgerType.value, stockOpType.value)
  );

  /** 可转债转股：只走证券账户，自带提交按钮（与兑付同为准入形态） */
  const isBondConvert = computed(() =>
    isBondConvertOf(currentLedgerType.value, stockOpType.value)
  );

  const isDividendLike = computed(() =>
    isDividendLikeOf(
      currentLedgerType.value,
      stockOpType.value,
      fundOpType.value
    )
  );

  const isSplit = computed(() =>
    isSplitOf(currentLedgerType.value, stockOpType.value, fundOpType.value)
  );

  /** DividendForm 的子模式：split 优先，其次按证券/基金分流 */
  const dividendMode = computed(() =>
    dividendModeOf(isSplit.value, currentLedgerType.value, stockOpType.value)
  );

  /** 「确认记账」实际走哪条提交通道（buy / sell / dividend / bond_redeem） */
  const opTypeComputed = computed<SubmitOpType>(() =>
    submitOpTypeOf(
      isDividendLike.value,
      isSplit.value,
      stockOpType.value,
      fundOpType.value
    )
  );

  /**
   * 可选的账户列表。
   *
   * 卖出类与转换只列「有可卖持仓」的账户（`sellableLedgerIds` 由 SellForm /
   * ConversionForm 上报）；兑付**不**在此列——它的持仓由表单自己加载，
   * 没有债券持仓的账户选进去只会看到「无债券持仓」的空提示，比藏掉账户更好懂。
   */
  const tradableLedgers = computed(() => {
    const list = ledgers.value.filter(l => l.ledger_type !== "property");
    if (isSellLike.value || fundOpType.value === "convert") {
      return list.filter(l => sellableLedgerIds.value.includes(l.id));
    }
    return list;
  });

  return {
    isSellLike,
    isRedeemLike,
    isBondConvert,
    isDividendLike,
    isSplit,
    dividendMode,
    opTypeComputed,
    tradableLedgers
  };
}
