import { computed, type Ref } from "vue";
import type { LedgerListItem } from "@/api/ledger";
import {
  buyOpTypeOf,
  dividendModeOf,
  formOfOp,
  isSellLikeOf,
  opLabelOf,
  submitOpTypeOf,
  type ManualFormKind,
  type OpCatalogItem,
  type SubmitOpType
} from "./manualEntryModel";

/**
 * 完整记账页的**操作派生层**（从 `index.vue` 搬出；M29 起输入从「两个硬编码操作码」
 * 换成「后端目录 + 单个 canonical 操作码」）。
 *
 * 页面模板与提交通道读的都是这一份判定（`formKind` / `isSellLike` / `dividendMode` /
 * `opTypeComputed` / `tradableLedgers`）——两处各写一遍会漂移，表现是「点了没反应」
 * 或提交错通道。
 *
 * 搬出的直接原因：加「债券兑付」时 `index.vue` 从 394 行涨到 415 行，
 * 撞上 `check_vue_size` 的 400 行阈值（只减不增）。按门禁提示「把涨出来的部分拆出去」，
 * 拆的应该是这层派生，而不是把注释删掉凑数。
 */
export function useManualOpDerived(deps: {
  currentLedgerType: Ref<string | null>;
  opCode: Ref<string | null>;
  operations: Ref<readonly OpCatalogItem[]>;
  catalogLoading: Ref<boolean>;
  catalogFailed: Ref<boolean>;
  ledgers: Ref<LedgerListItem[]>;
  sellableLedgerIds: Ref<number[]>;
}) {
  const {
    currentLedgerType,
    opCode,
    operations,
    catalogLoading,
    catalogFailed,
    ledgers,
    sellableLedgerIds
  } = deps;

  /** 当前操作由哪张表单承接（模板据此渲染；null = 无实现 / 无可用操作） */
  const formKind = computed<ManualFormKind | null>(() =>
    formOfOp(currentLedgerType.value, opCode.value)
  );

  const isSellLike = computed(() =>
    isSellLikeOf(currentLedgerType.value, opCode.value)
  );

  /** DividendForm 承接的操作（现金分红 / 红利再投 / 送股拆分 / 红利税补扣共用一张表单） */
  const isDividendForm = computed(
    () =>
      formKind.value === "dividend" ||
      formKind.value === "split" ||
      formKind.value === "dividend_reinvest"
  );

  /** DividendForm 的子模式：按操作码分流（split / dividend_reinvest / dividend_tax / dividend） */
  const dividendMode = computed(() => dividendModeOf(opCode.value));

  /** BuyForm 实际提交的 op_type（配股缴款 / 新股中签记自身码，其余 buy） */
  const buyOpType = computed(() => buyOpTypeOf(opCode.value));

  /** 「确认记账」实际走哪条提交通道（buy / sell / dividend / bond_redeem） */
  const opTypeComputed = computed<SubmitOpType>(() =>
    submitOpTypeOf(currentLedgerType.value, opCode.value)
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
    if (isSellLike.value || opCode.value === "fund_convert") {
      return list.filter(l => sellableLedgerIds.value.includes(l.id));
    }
    return list;
  });

  /**
   * 表单区的占位文案：目录加载中 / 拉取失败 / 没选中操作 / 选了但本页还没实现。
   * 写在一处，免得模板里再叠三元。
   */
  const placeholderText = computed(() => {
    if (catalogLoading.value) return "操作类型加载中…";
    if (catalogFailed.value) return "操作类型加载失败，请切换账户或刷新重试";
    if (!opCode.value) return "暂无可用的操作类型";
    return `${opLabelOf(operations.value, opCode.value)} 功能开发中`;
  });

  return {
    formKind,
    isSellLike,
    isDividendForm,
    dividendMode,
    buyOpType,
    opTypeComputed,
    tradableLedgers,
    placeholderText
  };
}
