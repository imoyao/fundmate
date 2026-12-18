// frontend/src/views/product/components/fundPositionFormat.ts
/**
 * 股票仓位文案口径（源 GitHub issue imoyao/fundmate#3700）。
 *
 * 数据源：`funds.equity_position` / `equity_position_period`，口径是**行业配置合计**
 * （不是「前十大重仓之和」），详见 `docs/spec/data-model.md` §5.16。
 *
 * ## 两条口径收在这里的理由
 *
 * 1. **报告期必须跟着值一起出现**。仓位是季报快照、不是实时值：只显示「76.43%」，
 *    读者会把它当当下持仓；带上「（2026Q2）」才是完整事实。无报告期时值仍可展示。
 * 2. **缺失 ≠ 0%**。部分 QDII / ETF 联接无行业配置数据，写 0 就是编造数据——缺失
 *    一律返回 null，由调用方显示「—」。
 */

/**
 * 股票仓位文案，如「76.43%（2026Q2）」。
 *
 * @param position 占净值比例（%）；null / undefined = 无该数据
 * @param period 对应报告期（如 2026Q2）；缺失时不拼括号
 * @returns 文案；缺失或值非法时返回 null（调用方显示「—」）
 */
export function formatEquityPositionText(
  position: number | null | undefined,
  period: string | null | undefined
): string | null {
  if (position == null || !Number.isFinite(position) || position < 0) {
    return null;
  }
  const value = `${position.toFixed(2)}%`;
  return period ? `${value}（${period}）` : value;
}
