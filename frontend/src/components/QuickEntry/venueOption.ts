import type { SecurityOption } from "./composables/useSecuritySearch";

/**
 * 交易场所（场内 / 场外申购）的身份派生。
 *
 * ## 为什么单独一层
 *
 * 原先的做法是「开关直接把选项对象改写成场外形，再回流入父层当 v-model」。
 * 这有三处硬伤，2026-12-06 真机复现（`#/investment/manual` → 华泰证券 → 搜 161715 → 点场外）：
 *
 * 1. `BuySecuritySearchField` 的 `el-select` 用 `value-key="symbol"` 认选中项。开关把
 *    `SZ161715` 改成裸码 `161715` 后，模型再也匹配不到候选，element-plus 的
 *    `getOption` 落到 `currentLabel: value.label`（SecurityOption 无该字段）⇒ **输入框显示为空**；
 * 2. 开关自己的显示条件是「symbol 带 SH/SZ/BJ 前缀」——它改写的正是这个前缀 ⇒ 点一下
 *    **自己把自己藏起来**，用户再也切不回场内；
 * 3. 父层把派生对象存进 `ref` 后是 reactive 代理，开关里 `opt === lastEmitted` 的引用比较
 *    永远为假 ⇒ 派生对象被当成「新选中」，`original` 被覆盖成场外形，回退也回不去。
 *
 * 结论：**场所是交易的属性，不是搜索标的的属性。** 搜索原形（带前缀的场内形态）只在
 * 搜索控件里当身份，实际交易身份由「原形 + 场所」派生，写库时才落裸码。
 */

export type VenueMode = "exchange" | "otc";

/** 场内形态：交易所前缀 + 6 位代码（SZ161715 / SH501010 / BJ430017） */
const EXCHANGE_PREFIX = /^(?:SH|SZ|BJ)(?=\d{6}$)/i;

export function hasExchangePrefix(symbol: string): boolean {
  return EXCHANGE_PREFIX.test((symbol ?? "").trim());
}

export function stripExchangePrefix(symbol: string): string {
  return (symbol ?? "").trim().replace(/^(?:SH|SZ|BJ)/i, "");
}

/**
 * 该不该显示「交易场所」开关：股票账户搜到的场内 LOF / ETF。
 *
 * 判据只认**搜索原形**（带前缀）。不要放宽成「裸码也认」——那等于让开关对
 * 自己派生出来的形态成立，隐藏与回退的互相触发又回来了（见文件头第 2 条）。
 */
export function supportsVenueToggle(
  option: SecurityOption | null | undefined,
  ledgerType?: string
): boolean {
  return (
    ledgerType === "stock" &&
    Boolean(option) &&
    ["etf", "fund"].includes(option!.type) &&
    hasExchangePrefix(option!.symbol)
  );
}

/**
 * 场外形：裸码 + `type='fund'`。
 *
 * 后端按 `asset_type` 推断场所（`core/venues.py`），裸码 + fund 即 OTC，净值价天然
 * 落在撮合区间之外；`price_basis` 由载荷层显式带（见 `buyFormPayload.isOtcNavPurchase`）。
 * 返回**新对象**，不改写入参：搜索原形要一直供 `el-select` 使用。
 */
export function toOtcOption(base: SecurityOption): SecurityOption {
  return {
    ...base,
    symbol: stripExchangePrefix(base.symbol),
    type: "fund",
    market: "CN_A",
    otc: true
  };
}

/**
 * 搜索原形 + 场所 → 实际交易身份。场内原样返回同一引用（派生不该改动物件）。
 */
export function resolveTradeOption(
  base: SecurityOption | null | undefined,
  mode: VenueMode
): SecurityOption | null {
  if (!base) return null;
  return mode === "otc" ? toOtcOption(base) : base;
}
