import { productRoute } from "@/utils/productIdentity";

/**
 * 六位股票代码 → 站内个股详情路由（`/product/stock/SH601899`）。
 *
 * ## 为什么前缀是「按首位补」而不是查表
 *
 * 上游给的股票代码常是裸六位（持仓明细、经理重仓都是），而站内路由要交易所前缀。
 * 判据只有首位：`6` → 沪、`0`/`3` → 深。
 *
 * ## 为什么北交所 / 港股 / 非六位一律返回空串
 *
 * 北交所（`4` / `8` 开头）与港股（5 位，如 `00700`）站内**未收录**，
 * 硬拼前缀会造出死链——那比「不可点」更糟：用户点了跳 404，会以为站点坏了。
 * 故返回 `""`，调用方据此渲染成纯文本（不建链、不加 hover 暗示）。
 *
 * 与后端 `to_contract_market` 同思路（同一份前缀规则，两处各管一端）。
 */
export function stockDetailRoute(code: string | null | undefined): string {
  const c = (code || "").trim();
  if (!/^\d{6}$/.test(c)) return "";
  const prefix = c.startsWith("6")
    ? "SH"
    : c.startsWith("0") || c.startsWith("3")
      ? "SZ"
      : "";
  return prefix
    ? productRoute({ assetType: "stock", symbol: `${prefix}${c}` })
    : "";
}
