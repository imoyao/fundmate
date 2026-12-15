// 绑定提交载荷（连接抽屉 → 页面）：上游账户与本地账本都来自选择，不收自由文本。
export type McpBindPayload = {
  group: string;
  upstreamAccountId: string;
  /** 上游账户显示名：带进对账页的 query.name，页头不用再回查 */
  accountName: string;
  ledgerId: number;
};
