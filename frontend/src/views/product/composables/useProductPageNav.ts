import type { Ref } from "vue";
import type { ProductResolveResult } from "@/api/products";
import { usePageNav } from "@/composables/usePageNav";

/**
 * 产品详情页的页内导航（#1968 子卡）——共享 `usePageNav` 的产品配置层。
 *
 * 通用滚动机制（scroll-spy / 跳转动画 / 用户接管 / MutationObserver 补扫）
 * 已上提到 `src/composables/usePageNav.ts`（2026-10-25，配合组合详情 / 复盘
 * 页接入 PageNav + PageToc）；本文件只剩产品页专属的两件事：
 *
 * 1. 锚点 → 标签映射表（与各区块 SectionHeader 标题逐字一致）；
 * 2. 股票 / ETF 的动态标签特判（`ProductStockSection.sectionTitle` 随品类），
 *    以及品类切换时的重扫（经 `rescanOn` 下发）。
 */
const NAV_LABELS: Record<string, string> = {
  "nav-position": "我的持仓",
  "nav-trend": "走势",
  "nav-transactions": "交易记录",
  // 历次清仓轮次：清仓后仍可回溯，与「交易记录」并排
  "nav-cleared": "清仓轮次",
  "nav-fund": "费率与费用",
  "nav-performance": "业绩与风险",
  // 持有人与利润（P6-3 #4196）：区块真实渲染却没登记标签 ⇒ 目录少一项（与锚点数对不上）。
  // 标签与 SectionHeader 标题「持有人与利润」逐字一致。
  "nav-holder-profit": "持有人与利润",
  // 基金诊断（#1968）：五维雷达 + 一句话结论，标题与 SectionHeader 逐字一致
  "nav-diagnosis": "基金诊断",
  // 基金对比预判候选（#1968）：标题与 SectionHeader 逐字一致
  "nav-compare-predict": "基金对比",
  // 「行业配置 + 持仓明细」共用一个容器端点（#2029 卡 C），合并为一个入口
  "nav-holdings": "行业与持仓",
  // 相似基金（#2480）：韭圈儿 simfund，详情页独立区块，需可点击跳转
  "nav-similar": "相似基金",
  // 投资风格（#2478）：韭圈儿月度风格箱，晨星式 8 分类 + 漂移信号，需可点击跳转
  "nav-style": "投资风格",
  // 市场背景（400f3eef 起基金 / 指数也渲染完整卡）：区块真实渲染却没登记标签，
  // scan() 会跳过它 + DEV 告警 ⇒ 目录少一项（与页面上真实区块数对不上）。
  // 标签与 SectionHeader 标题「市场背景」逐字一致。
  "nav-market-context": "市场背景",
  "nav-index": "指数资料",
  // ETF 跟踪偏离（#1944）：仅 ETF 品类渲染，标题与 SectionHeader 逐字一致
  "nav-etf-tracking": "跟踪偏离",
  // 财报红旗（#1946）：仅股票品类渲染，标题与 SectionHeader 逐字一致
  "nav-financials": "财报红旗",
  // 基金经理详情：卡标题已改「投资档案」（与页头副标「基金经理」去重，#1734）
  "nav-manager": "投资档案",
  // 投顾组合（2026-11 重设计）：从「一张卡」拆成六块，各自可跳。
  // 标签与各区块 SectionHeader 标题**逐字一致**（读屏与视觉同一套词汇）。
  "nav-advisor": "概览",
  "nav-advisor-returns": "收益与风险",
  "nav-advisor-holdings": "成分基金",
  "nav-advisor-adjusts": "主理人调仓",
  "nav-advisor-compare": "与我账户的对照",
  "nav-advisor-archive": "组合档案",
  // 可转债「条款与强赎」卡 + 「下修历史」表（#1875）：本地条款数据是这只债的本体，
  // 排在「深度分析」（集思录外链）之前；标签与容器区块语义一致。
  "nav-bond-clause": "条款与下修",
  "nav-bond": "深度分析",
  "nav-related": "关联标的",
  "nav-external": "更多数据",
  "nav-pro": "高级洞察 Pro",
  // 策略信号（2026-12-18）：紧邻 Pro 区块的信息型区块，标题与 SectionHeader 逐字一致
  "nav-signal": "策略信号",
  // 页内解读（#1356）：按需生成的 AI 关联解读，标题与 SectionHeader 逐字一致
  "nav-narrative": "页内解读"
};

/** 股票 / ETF 的区块标题是动态的，导航标签随之 */
function labelFor(
  id: string,
  assetType: string | undefined
): string | undefined {
  if (id === "nav-stock") {
    return assetType === "etf" ? "ETF 行情" : "股票行情";
  }
  return NAV_LABELS[id];
}

export function useProductPageNav(
  product: Ref<ProductResolveResult | null>,
  container: Ref<HTMLElement | undefined>
) {
  return usePageNav(container, {
    labels: NAV_LABELS,
    resolveLabel: id => labelFor(id, product.value?.asset_type),
    rescanOn: () => product.value,
    sectionQuery: "section"
  });
}
