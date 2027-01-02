<!--
  ProductDetailSections · 产品详情页正文区块栈
  （#980 批 B11 从 `views/product/detail.vue` 抽出）

  ## 为什么是「多根」而不是包一层 div

  `.product-detail__main` 靠 `display: flex; flex-direction: column; gap: var(--space-5)`
  控制**直接子节点**之间的节奏（设计笔记 §13）。若本组件返回单根容器，父级 flex 只剩
  一个子项，gap 全部失效 —— 一页 9~14 张卡片会互相贴住。故这里刻意不包壳，
  让这些 Section 直接成为 `.product-detail__main` 的子节点。

  ## 区块顺序不是随手排的

  「表现 → 归因 → 风险 → 配置」的递进动线（见下方各块注释），且每块的 `v-if` 按品类
  门控：基金的块不给股票渲染、经理的块只认 `manager`。改顺序或改条件前先读那块的注释，
  里面记着它为什么在这个位置（多数是被用户反馈纠正过一次的）。

  `#sections` 插槽保留：目前全仓无人传入（`grep '#sections'` 只有本文件），但它是
  「后续区块槽位」的约定入口，删掉会让后来者以为这里不支持扩展。
-->
<template>
  <!-- 首屏概览卡（2027-01 重构，原识别卡）：指标带 + 事实网格 + 诊断条。
       名称 / 代码 / 类型 / 持有状态归页头（PageHeaderBar 及其副标题插槽）。
       股票/ETF 的申万行业背景作为概览卡事实网格里的一格注入（单行业，不独占整卡）；
       基金/指数的多行业分布仍走下方完整「市场背景」卡。 -->
  <ProductIdentityCard :product="product">
    <!-- 必须用具名插槽 #marketContext：识别卡只在 $slots.marketContext 存在时
         渲染「申万行业」事实项（无默认插槽），不带 name 会被静默丢弃。 -->
    <template
      v-if="product.asset_type === 'stock' || product.asset_type === 'etf'"
      #marketContext
    >
      <ProductMarketContextSection
        compact
        :symbol="product.symbol"
        :asset-type="product.asset_type"
      />
    </template>
  </ProductIdentityCard>

  <!-- 投顾组合·概览（2026-11 重设计 §01）：**紧跟识别卡**，首屏先给结论——
       最新净值 + 四个关键指标 + 策略。此前净值与回撤埋在 `AdvisorFacts` 八格的
       第 7、8 位、字号与「平台」一样大；现在它们是首屏主数字。
       概览必须排在走势之前：走势答「曲线长什么样」，概览答「现在怎么样、代价多大」，
       结论先行（design.md）。同一份档案由 advisorProfileCache 与下部区块共用，
       不会因两处挂载而发两次请求。 -->
  <AdvisorOverview
    v-if="product.asset_type === 'portfolio'"
    id="nav-advisor"
    :code="product.symbol"
  />

  <!-- 我的持仓（#1966）：仅在该家庭确实持有时才拉取。
       未登录时 has_position 为 null（resolve 是「可选登录」端点），此时不渲染——
       否则等于拉一个 401 再显示成「暂无持仓」，把「未知」说成「没有」。 -->
  <ProductPositionSection
    v-if="product.has_position === true"
    id="nav-position"
    :symbol="product.symbol"
    :market="product.market"
    :asset-type="product.asset_type"
  />

  <!-- 走势（#1967）：默认 3M、无数据显空态、口径脚注写明数据日期与来源。
       位置恢复设计 §5 的 B 位（「我的持仓」之后、「公开资料」之前）——
       #1967 合入时为避免与 #1966 持仓区块互相 rebase，曾把本卡放到 slot 之后，
       结果沉到最后一屏（关联标的 / 外链之后），与「走势是用户最关注的指标」
       这一反馈正相反。各卡现均已合入，错开锚点的理由不再成立。
       无序列数据源的品类（manager / portfolio / 无日线的 index）由组件自行
       整卡不渲染（kind 为空串），不会在首屏顶一张空卡。 -->
  <ProductTrendSection
    id="nav-trend"
    :symbol="product.symbol"
    :asset-type="product.asset_type"
    :has-position="product.has_position === true"
  />

  <!-- 交易记录（#2104）：门控在本次改动中从 `has_position` 改为 `has_history`。
       原来的理由是「无持仓不可能有流水」，但那句只对「从没买过」成立——**清仓后
       持仓行被删、流水还在**，于是老清仓用户点进详情页看不到自己任何一笔交易，
       等于把复盘入口封了。现在按「有没有过流水」判定（判据 `showsMyHistory`）：
       - 没买过 → 不渲染（不白拉一次接口、不留空卡）；
       - 持有中 / 已清仓 → 渲染，且清仓用户能一路回溯到完整的买卖记录。 -->
  <ProductTransactionSection
    v-if="showsMyHistory(product)"
    id="nav-transactions"
    :symbol="product.symbol"
    :asset-type="product.asset_type"
    @changed="emit('changed')"
  />

  <!-- 历次清仓轮次：与交易记录同门控，排在它之后——
       先看「一笔一笔」再上升到「一轮一轮」，与复盘时的实际顺序一致。
       单标的**不给胜率/盈亏比**：一个标的清过两三轮回，样本量撑不起比率，
       给了只会被当成结论。 -->
  <ProductClearedSection
    v-if="showsMyHistory(product)"
    id="nav-cleared"
    :symbol="product.symbol"
  />

  <!-- 费率与费用（原「基金资料」）：仅基金品类渲染。申赎费率按档位成两张分档表
       （全页费率唯一出处），附 A/C 平衡天数、业绩基准、科普折叠与交易时间线。
       「我的成本 / 持有收益」在上面的持仓区块，不重复取数。 -->
  <ProductFundSection
    v-if="product.asset_type === 'fund'"
    id="nav-fund"
    :symbol="product.symbol"
    :market="product.market"
    :venue="product.venue"
    :asset-type="product.asset_type"
    :display-name="product.display_name"
  />

  <!-- 业绩与风险（#2029 卡 B）：仅基金品类渲染。区间收益 + 最大回撤 + 年化波动率，
       后端基于 daily_worth.acc_nav 现算，与自选域同源；货基走万份收益 / 七日年化分支。 -->
  <ProductPerformanceSection
    v-if="product.asset_type === 'fund'"
    id="nav-performance"
    :symbol="product.symbol"
  />

  <!-- 持有人与利润（P6-3 #4196）：基金层面公开披露口径（机构占比趋势 / 经理自持区间 /
       盈利投资者占比 / 资金加权 vs 时间加权 / 规模三分解 / 费用与换手），与走势卡内的
       `ProductProfitPanel.vue`（用户账户累计已实现盈亏）分母不同，不混用。 -->
  <ProductHolderProfitSection
    v-if="product.asset_type === 'fund'"
    id="nav-holder-profit"
    :symbol="product.symbol"
  />

  <!-- 基金诊断（#1968）：紧跟业绩与风险，用同类内分位给五维雷达 + 一句话结论；
       卡内直接挂「加入对比 / 设提醒」，不跳走。仅基金品类渲染。 -->
  <ProductFundDiagnosisSection
    v-if="product.asset_type === 'fund'"
    id="nav-diagnosis"
    :product="product"
  />

  <!-- 基金对比预判（#1968）：自选 / 最近浏览 / 同赛道 / 热门候选，复用对比篮子；
       只并排客观数值，不排序不推荐。仅基金品类渲染。 -->
  <ProductComparePredictSection
    v-if="product.asset_type === 'fund'"
    id="nav-compare-predict"
    :product="product"
  />

  <!-- 高级洞察 Pro（#2272 · #994）：**紧跟业绩与风险**（用户反馈：高价值模块
       不该沉在关联标的之后——业绩与风险答「这只产品本身表现如何」，高级洞察答
       「为什么、接下来怎样」，是同一问题的自然延伸，放一起形成
       「表现 → 归因 → 风险 → 配置」的递进动线）。建设期只放占位 + 付费墙壳，
       模块内容随后端 Phase 位逐个上线。自门控 fund / etf，见组件头。 -->
  <ProductProSection id="nav-pro" :product="product" />

  <!-- 策略信号：紧跟 Pro、在「行业与持仓」之前（设计 §4.3），把「为什么是这个状态」接在「接下来怎样」之后。 -->
  <ProductSignalSection :product="product" />
  <!-- 行业配置 + 持仓明细（#2029 卡 C）：仅基金品类渲染。两张卡共用一个端点，
       容器组件取一次数分发给两个纯展示子组件（各自取数就是重复往返）。
       无披露数据时整块不渲染——持仓明细没有这层壳会渲染出一个只有标题和
       「暂无数据」的空块，正是 §6 诚实降级要避免的噪声。 -->
  <ProductHoldingsSections
    v-if="product.asset_type === 'fund'"
    anchor-id="nav-holdings"
    :symbol="product.symbol"
  />

  <!-- 相似基金（#2480）：仅基金品类渲染。韭圈儿相似度名单（免登录、
       按需取 + 后端 6h 缓存，不落库）。上游取数失败按「暂时取不到」
       降级，与「上游无相似名单」的空态分开渲染——契约要求，
       详见 services/fund/similar_fund_service.py。相似度口径是上游黑盒，
       区块脚注注明来源；similarity 为 null（上游未打分）渲染「—」。 -->
  <ProductSimilarSection
    v-if="product.asset_type === 'fund'"
    id="nav-similar"
    :symbol="product.symbol"
  />

  <!-- 投资风格（#2478）：韭圈儿月度风格箱，晨星式 8 分类 + 漂移信号 +
       历史走势。仅基金品类渲染（股票/ETF/指数不在风格箱口径内）。 -->
  <ProductStyleSection
    v-if="product.asset_type === 'fund'"
    id="nav-style"
    :symbol="product.symbol"
  />

  <!-- 场内行情（#1969 股票 / #1974 ETF）：两者同为 `securities` 表口径、共用
       `stock-profile` 端点，故合并渲染（ETF 不是基金，不能挂 `fund-profile`——
       那个端点只查 funds 表 6 位场外裸码，ETF 场内码会 404）。
       走势曲线由上面的走势区块复用同一份行情源，本区块只补「资料 + 区间高低」。 -->
  <ProductStockSection
    v-if="product.asset_type === 'stock' || product.asset_type === 'etf'"
    id="nav-stock"
    :symbol="product.symbol"
    :market="product.market"
    :asset-type="product.asset_type"
  />

  <!-- 财报红旗（#1946）：仅股票品类渲染。六类财务事实异常 + 关键指标；
       挂在行情之后（同品类动线：先看行情、再看这家公司赚不赚钱）。
       数据源是东财公开三表，按需抓不落库；缺数逐项「数据不足」。 -->
  <ProductFinancialFlags
    v-if="product.asset_type === 'stock'"
    id="nav-financials"
    :symbol="product.symbol"
  />

  <!-- ETF 跟踪偏离（#1944）：仅 ETF 品类渲染。三层拆解（费率拖累 / 残差 / 折溢价扰动）
       + 折溢价率；挂在 ETF 行情之后（同一品类动线：先看行情、再看跟得准不准）。
       无「指数↔ETF」关联记录时整块给原因，不摆空壳。 -->
  <ProductEtfTracking
    v-if="product.asset_type === 'etf'"
    id="nav-etf-tracking"
    :symbol="product.symbol"
  />

  <!-- 指数资料与估值（#2028）：仅指数品类渲染。名录 + 中证官方 PE / 股息率 +
       PE 历史分位（乐咕月频近 5 年窗口现算，#1407 拍板口径）。分位样本不足时
       给定调说明而非空指标（诚实降级）。 -->
  <ProductIndexSection
    v-if="product.asset_type === 'index'"
    id="nav-index"
    :symbol="product.symbol"
  />

  <!-- 市场背景完整卡（形态二）：只给**多行业**品类——基金（持仓穿透 sw1）与指数
       （成分股聚合 sw1），展示行业分布 + 拥挤度 + 一步下钻探市行业情绪。
       股票/ETF 是单申万行业，已降级为识别卡里的一个指标，不再独占整卡。 -->
  <ProductMarketContextSection
    v-if="product.asset_type === 'fund' || product.asset_type === 'index'"
    id="nav-market-context"
    :symbol="product.symbol"
    :asset-type="product.asset_type"
  />

  <!-- 基金经理（#1970）：仅经理品类渲染。入参是 mgr_code 而非姓名——库内实测
       119 组重名（最多「吴昊」6 位），姓名不是唯一键。注意 `product.symbol` 不是
       `managers.mgr_code` 原值：自选/搜索进来带 `MGR_` 前缀，且会被
       `resolve_product_identity` 大写化。这里**原样透传**，归一由后端
       `services/manager/manager_code.py` 收口（曾因两边都没归一，每张经理页都空白）。
       任职起止 / 规模 / 任期回报实测填充率 0%，
       逐项降级「—」并在整片为空时给出定调说明（不显示「暂无数据」白块）。 -->
  <ProductManagerSection
    v-if="product.asset_type === 'manager'"
    id="nav-manager"
    :mgr-code="product.symbol"
  />

  <!-- 经理深度分析（2026-12-23 S4）：付费功能，独立成卡。
       不并进「投资档案」——档案全员可见，合并会让付费墙把整张档案也挡掉。
       入参同样是原始 symbol（归一收口在后端 `services/manager/manager_code.py`）。 -->
  <ManagerDeepAnalysis
    v-if="product.asset_type === 'manager'"
    id="nav-manager-deep"
    :mgr-code="product.symbol"
  />

  <!-- 投顾组合（#1975）：仅投顾组合品类渲染。入参是平台组合码
       （advisor_portfolios.code，如 ZH012926）——路由 `/portfolio/<symbol>`
       传下来的就是它。组合类标的**不展示代码**（设计 §2.6），靠「名称 + 平台 +
       机构」识别（设计要求写的「主理人」实测填充率只有 1.9%，故锚点落在机构上）。
       2026-11 重设计：**概览已上移到识别卡之后**（见上方 AdvisorOverview），
       这里只剩另外五块（收益与风险 / 成分基金 / 调仓 / 账户对照 / 档案），
       各自带锚点、各自降级。 -->
  <ProductAdvisorSection
    v-if="product.asset_type === 'portfolio'"
    :code="product.symbol"
  />

  <!-- 关联标的（#1976）：指数 ↔ 场内 ETF ↔ 场外联接，对所有品类都可能有关系，
       故不按asset_type 过滤（持仓里的债券/基金同样可能有联接基金）。
       无关联降级「—」并附覆盖率说明；关系覆盖率约 66.4%（缺口见 #1419）。 -->
  <ProductRelatedSection
    id="nav-related"
    :symbol="product.symbol"
    :asset-type="product.asset_type"
  />
  <!-- 后续区块槽位：走势 / 费率与费用 等由 #1967-#1971 各自注入。
       刻意不渲染 mock 占位（设计 §10「不用 mock / 演示数据占位」）。 -->
  <slot name="sections" />

  <!-- 可转债条款博弈（#1875）：「条款与强赎」卡 + 「下修历史」表，仅可转债品类渲染。
       数据一次来自 `bond-profile` 端点（条款快照 + 下修历史 rows + 区间行情）。
       门控在容器内：无数据时两张卡都不渲染（不留空框、不影响其余区块）。
       位置在「深度分析 / 更多数据」之前——本地条款数据是这只债的**本体**，
       外链是它的补位（#1971 一期只做外链，是因为当时下修历史没有出口）。 -->
  <ProductBondSections
    v-if="product.asset_type === 'bond'"
    id="nav-bond-clause"
    :symbol="product.symbol"
  />

  <!-- 可转债深度分析（#1971）：一期只做集思录外链，不做内部详情区块。
       设计 §6/§10 拍板：本地条款已含到期收益与正股 PB（#1400 / #2575），但下修历史 /
       下修进度仍缺，与其用残缺数据做一个「看起来完整」的页面，不如交给集思录。
       #1875 起「条款与强赎」「下修历史」已有本地区块，本卡仍保留——盘口 / 成交明细 /
       逐日条款曲线这类深度行情外包给集思录（issue 边界：不做全量行情终端）。 -->
  <BondExternalLinkCard
    v-if="product.asset_type === 'bond'"
    id="nav-bond"
    :bond-code="product.symbol"
  />

  <!-- 页内解读（#1356）：按需生成，只依据本页已有客观数据做跨区块关联解读，
       固定带「AI 生成 · 待核对」徽标，与上面的客观区块分层；自由追问走「继续追问」
       跳账本精灵、共用大模型额度。覆盖基金 / 股票 / 指数 / ETF 四品类。 -->
  <ProductNarrativeSection
    v-if="
      product.asset_type === 'fund' ||
      product.asset_type === 'stock' ||
      product.asset_type === 'index' ||
      product.asset_type === 'etf'
    "
    id="nav-narrative"
    :symbol="product.symbol"
    :asset-type="product.asset_type"
    :name="product.display_name || product.symbol"
  />

  <!-- 更多数据（#1969）：我们不做行情终端——资金流 / 盘口 / 财务这类深度数据
       交给专业站，「深度研究」外包出去比半吊子自建更诚实。品类无对应站点时
       该卡自己不渲染（见 ProductExternalLinksSection）。 -->
  <ProductExternalLinksSection
    id="nav-external"
    :symbol="product.symbol"
    :asset-type="product.asset_type"
    :market="product.market"
  />
</template>

<script setup lang="ts">
import BondExternalLinkCard from "@/components/BondExternalLinkCard/index.vue";
import ProductBondSections from "./ProductBondSections.vue";
import type { ProductResolveResult } from "@/api/products";
import AdvisorOverview from "./advisorSection/AdvisorOverview.vue";
import ProductAdvisorSection from "./ProductAdvisorSection.vue";
import ProductExternalLinksSection from "./ProductExternalLinksSection.vue";
// #2029：detail.vue 曾用了本组件却漏掉 import，Vue 只发「Failed to resolve component」
// warning 就静默不渲染 —— 基金详情页从上线起就没有基金资料区块。搬到这里后风险不变，
// 勿再删这一行（e2e/product-detail-* 有断言兜着）。
import ProductFundSection from "./ProductFundSection.vue";
import ProductHolderProfitSection from "./ProductHolderProfitSection.vue";
import ProductHoldingsSections from "./ProductHoldingsSections.vue";
import ProductIdentityCard from "./ProductIdentityCard.vue";
import ProductIndexSection from "./ProductIndexSection.vue";
import ManagerDeepAnalysis from "./mgrSection/ManagerDeepAnalysis.vue";
import ProductManagerSection from "./ProductManagerSection.vue";
import ProductMarketContextSection from "./ProductMarketContextSection.vue";
import ProductNarrativeSection from "./ProductNarrativeSection.vue";
import ProductPerformanceSection from "./ProductPerformanceSection.vue";
import ProductFundDiagnosisSection from "./ProductFundDiagnosisSection.vue";
import ProductComparePredictSection from "./ProductComparePredictSection.vue";
import ProductPositionSection from "./ProductPositionSection.vue";
import ProductProSection from "./ProductProSection.vue";
import ProductRelatedSection from "./ProductRelatedSection.vue";
import ProductSimilarSection from "./ProductSimilarSection.vue";
import ProductSignalSection from "./ProductSignalSection.vue";
import ProductEtfTracking from "./ProductEtfTracking.vue";
import ProductFinancialFlags from "./ProductFinancialFlags.vue";
import ProductStockSection from "./ProductStockSection.vue";
import ProductStyleSection from "./ProductStyleSection.vue";
import ProductTransactionSection from "./ProductTransactionSection.vue";
import ProductClearedSection from "./ProductClearedSection.vue";
import ProductTrendSection from "./ProductTrendSection.vue";
// 门控口径（has_history === true）收口在纯函数里，两处 v-if 共用一份
// （缺省 / null 一律不渲染——「未知」不能说成「没有」，源 GitHub imoyao/fundmate#3783）。
import { showsMyHistory } from "./productHistoryGate";

defineOptions({ name: "ProductDetailSections" });

/** resolve 出的产品实体：各区块自己按需取数，这里只做分发 */
defineProps<{ product: ProductResolveResult }>();

/** 交易记录的增删改可能改变 has_history / has_position：上抛给详情页重解析 */
const emit = defineEmits<{ changed: [] }>();
</script>
