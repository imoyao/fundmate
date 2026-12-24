// frontend/src/views/product/components/productHistoryGate.ts
/**
 * 产品详情页「我的交易记录 / 清仓轮次」两块的共同门控（#2104，源 GitHub imoyao/fundmate#3783）。
 *
 * 门控口径是 `has_history === true`（有没有过流水），**不是** `has_position`
 * （现在持不持有）：清仓后持仓行被删、`has_position` 变 false，但流水还在，
 * 按持仓门控会让清仓用户整块「我的」消失（#2104 修掉的就是这个）。
 *
 * ## 为什么收口在纯函数里
 *
 * 字段是可选 + 可为 null 的（`ProductResolveResult.has_history?: boolean | null`），
 * 缺省语义必须显式钉住，不能靠 `undefined` 恰好是 falsy：
 * - `true`  → 渲染（持有中 / 已清仓都渲染）；
 * - `false` → 不渲染（从未买过，不白拉接口、不留空卡）；
 * - `null` / `undefined` → **不渲染**（未登录或旧版后端没下发该字段 = 未知；
 *   把「未知」渲染成空卡等于撒一个「你没有交易」的谎）。
 *
 * `ProductDetailSections.vue` 的两处 `v-if` 都走这里，判据只留一份；
 * 单测见 `__tests__/productHistoryGate.spec.ts`。
 */
export function showsMyHistory(product: {
  has_position?: boolean | null;
  has_history?: boolean | null;
}): boolean {
  return product.has_history === true;
}
