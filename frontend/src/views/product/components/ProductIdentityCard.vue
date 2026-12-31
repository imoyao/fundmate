<!--
  ProductIdentityCard · 详情页识别卡（#1964 · 设计 §4）

  只放事实项（代码 / 市场 / 场所 / 持仓）。**名称与品类不在这里**——
  它们由 PageHeaderBar 页头承担（标题=产品名、副标题=品类）；卡内再排一次
  h2 名称 + 类型徽章是纯重复（用户实测「同一名称出现 4 次」，#2107 起删掉）。

  **「自选」也不在这里**（2026-11-26）：那是状态而非身份，且必须可操作
  （取消自选、看分组标签）——已移入页头控件 `ProductWatchToggle`，本卡只陈述
  「已持有」这类不可操作的持仓事实。未登录时 `has_position` 为 null
  （resolve 是「可选登录」端点），此时不渲染徽标——「未知」不是「没有」。

  **「代码」项按品类隐藏**（#2216 / #2228 · 设计 §2.6）：组合 / 经理类的 `symbol` 是
  内部编码（`MGR_98CE0328FFF1`、投顾组合的平台原生码），对使用者没有任何意义 ——
  这两类靠「名称 + 品类 + 平台 / 主理人」识别。判定收口在
  `productIdentityFacts.showsCodeItem`（含单测）：设计早就这么写了，是这里漏了落地
  （原先是**无条件**渲染）。

  为什么独立成组件：#1968 页内导航接线后 detail.vue 越过 400 行门禁线
  （scripts/check_vue_size.mjs），识别卡是纯展示、无取数，是最直接的拆出单元。
-->
<script setup lang="ts">
import { computed, onMounted } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import CopyCodeButton from "@/components/CopyCodeButton/index.vue";
import { useEnumLabels } from "@/composables/useEnumLabels";
import type { ProductResolveResult } from "@/api/products";
import { hasIdentityFacts, showsCodeItem } from "./productIdentityFacts";
import ProductHeroQuote from "./heroSection/ProductHeroQuote.vue";
import { HERO_QUOTE_ASSET_TYPES } from "./heroSection/productHeroModel";
import FundDiagnosisEntry from "./FundDiagnosisEntry.vue";

const props = defineProps<{
  product: ProductResolveResult;
}>();

// 市场 / 场所的中文标签来自后端 /api/utils/enums（**无前端镜像**，不像 asset_type
// 那样有同步回退），必须等拉取完成；marketLabel/venueLabel 读 enums ref，
// 拉到的瞬间模板自动重渲染。fetch 走模块级缓存，与宿主页的 ensure 是同一次请求。
const { ensure: ensureEnums, marketLabel, venueLabel } = useEnumLabels();

onMounted(() => {
  void ensureEnums();
});

/**
 * 有没有**身份事实**可放（代码 / 市场 / 场所）。
 *
 * 组合 / 经理类不展示代码（设计 §2.6），它们也没有市场 / 场所；若按「有任何一项
 * 就成卡」判，用户一旦自选了该组合，这一卡就变成**一张横贯整行、只写「自选 /
 * 已关注」的横幅**：不可操作（点不了取消自选）、也不携带可使用的事实。
 * 2026-11-26 用户实测：「这个自选直接一个横幅卡片……我不知道它的意义是什么。」
 *
 * 故判据收窄到身份事实（`hasIdentityFacts`，含单测）：状态徽标只能在卡片**已经
 * 因为身份事实而存在**时作为附加信息出现，不能自己撑起一张卡。
 */
const hasIdentity = computed(() => hasIdentityFacts(props.product));

/** 首屏「第一数字」锚点（#1734）：只给有行情口径的四个品类，其余品类不挂 */
const showHeroQuote = computed(() =>
  HERO_QUOTE_ASSET_TYPES.includes(
    (props.product.asset_type || "").trim().toLowerCase()
  )
);

/** 五维基金诊断只对场外基金开放（与诊断区块的门控一致） */
const showDiagnosisEntry = computed(
  () => (props.product.asset_type || "").trim().toLowerCase() === "fund"
);
</script>

<template>
  <CardBlock v-if="hasIdentity" class="product-detail__hero">
    <!-- 统一走详情页 facts-grid（_detail-common.scss）：label/value 上下左对齐，
         组件内不再自写同款网格与字号（用户 2026-12-25 反馈手写 flex 排版文字不对齐）。
         --compact 变体（2026-12-31）：基础版 1fr 轨道把 2 个格子拉满半屏、
         中段全是空洞（用户截图实测），这里轨道按内容收窄、整簇靠左。 -->
    <dl class="facts-grid facts-grid--compact product-detail__facts">
      <!-- 代码项按品类隐藏（#2216 / #2228 · 设计 §2.6）：组合 / 经理类的 symbol 是
           **内部编码**（`MGR_98CE0328FFF1` 经 resolve 大写化、投顾组合的平台原生码），
           对使用者没有任何意义 —— 这两类靠「名称 + 品类 + 平台 / 主理人」识别
           （经理靠「姓名 + 任职基金」）。其余品类照常展示。判定收口在
           `productIdentityFacts.showsCodeItem`（含单测）。 -->
      <div v-if="showsCodeItem(product.asset_type)" class="facts-grid__cell">
        <dt class="facts-grid__label">代码</dt>
        <dd class="facts-grid__value product-detail__symbol">
          <span>{{ product.symbol }}</span>
          <CopyCodeButton :value="product.symbol" label="复制产品代码" />
        </dd>
      </div>
      <div v-if="product.venue" class="facts-grid__cell">
        <dt class="facts-grid__label">场所</dt>
        <dd class="facts-grid__value">
          {{ venueLabel(product.venue) }}
        </dd>
      </div>
      <!-- 「自选」一项 2026-11-26 移入页头控件（`ProductWatchToggle`）：
           它是个**状态**，而且必须可操作（取消 / 看分组标签），识别卡只能陈述不能操作；
           两处并存还会互相打脸——页头取消自选后，这里的「已关注」不会消失。
           自选状态的唯一真相源是页头。 -->
      <div v-if="product.has_position === true" class="facts-grid__cell">
        <dt class="facts-grid__label">持仓</dt>
        <dd class="facts-grid__value">已持有</dd>
      </div>
      <!-- 市场 / 场所走 /enums 中文标签：#1969 前此处把 CN_A / SH / EXCHANGE
           这些内部词表原键直接排版给用户看，等于让用户去猜我们的枚举 -->
      <div v-if="product.market" class="facts-grid__cell">
        <dt class="facts-grid__label">市场</dt>
        <dd class="facts-grid__value">
          {{ marketLabel(product.market) }}
        </dd>
      </div>
      <!-- 申万行业背景指标（2026-12-16）：股票/ETF 单行业，作为概览卡的一个
           事实项塞进来，不独占整行卡片；基金/指数多行业仍走完整「市场背景」卡。
           取数与口径见 useMarketContext / ProductMarketContextSection(compact)。 -->
      <div v-if="$slots.marketContext" class="facts-grid__cell">
        <dt class="facts-grid__label">申万行业</dt>
        <dd class="facts-grid__value">
          <slot name="marketContext" />
        </dd>
      </div>
    </dl>

    <!-- 首屏「第一数字」锚点（#1734）：最新价/净值 + 当日涨跌 + 数据日期。
         此前价格埋在下方资料卡 / 行情卡的 14px 里，首屏只有四格身份小字，
         六张卡权重均等（用户反馈「不够鲜明」）。取数与口径在 heroSection/。 -->
    <div
      v-if="showHeroQuote || showDiagnosisEntry"
      class="product-detail__side"
    >
      <ProductHeroQuote v-if="showHeroQuote" :product="product" />
      <FundDiagnosisEntry v-if="showDiagnosisEntry" />
    </div>
  </CardBlock>
</template>

<style scoped>
/* 识别卡只有 facts + 可选 hero 锚点，无卡内标题（标题由页头承担，见组件头注释）。
   垂直居中：facts 收窄后整簇变矮，与右侧 quote 块顶对齐会显得左轻右重。 */
.product-detail__hero {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-compact) var(--space-loose);
  align-items: center;
  justify-content: space-between;
}

/* 仅补 flex 子项几何；列网格 / label / value 字号颜色全部来自全局 .facts-grid */
.product-detail__facts {
  flex: 1 1 auto;
  min-width: 0;
}

/* 右侧「第一数字」锚点列（此前零样式，纯靠外层 space-between 吊在最右）：
   纵向排布 quote 与诊断入口，列宽由最宽子项（诊断入口）决定。 */
.product-detail__side {
  display: flex;
  flex: none;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

/* 代码原样展示：不做缩写 / 不补前缀 / 不剥市场前缀 */
.product-detail__symbol {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  font-family: var(--font-mono, monospace);
}

/* 详情页复制按钮常显（不在表格行内，无需 hover 浮现） */
.product-detail__symbol :deep(.copy-code-btn) {
  opacity: 1;
}
</style>
