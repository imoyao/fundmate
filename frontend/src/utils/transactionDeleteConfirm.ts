/**
 * 删除单笔交易流水的确认文案（全站唯一来源，2026-11-12 抽取）。
 *
 * 同一句确认曾两处各写一份（持仓抽屉 `PositionTransactionsList` 与对账中心
 * 抽屉「投资轨迹」`ReconInvestmentTrail`），口径分叉只是时间问题。这里只出
 * **纯文本**；弹窗调用（ElMessageBox.confirm）与删除成功后的控制流由各容器
 * 自己接——控制流允许按容器差异微调，这句话不许再有第二个版本。
 *
 * 转托管腿必须说清楚「成组删除」：两腿同组，单删一条会留下无配对的半组，
 * 份额与成本双边都对不上。
 */
export function transactionDeleteConfirmText(
  label: string,
  opts?: { isTransfer?: boolean }
): string {
  if (opts?.isTransfer) {
    return "这是转托管的一条记录：删除会连同同组的转出/转入一起删掉，并按剩余流水重算两端持仓；若它本来就缺少配对腿，则只清理这条残留并重算持仓。";
  }
  return `删除后「${label}」的份额与成本会按剩余流水重算；若删的是建仓那笔，持仓会失去成本来源。`;
}
