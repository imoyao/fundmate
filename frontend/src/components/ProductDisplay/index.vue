<!-- src/components/ProductDisplay/index.vue -->
<!--
  产品信息单元格（名称 + # 代码 + 类型标签）。全站「产品列」唯一实现。

  ## 徽标（`badge`）加不加？——维护者照着这段自己判断（源 CNB #1684 四轮）
  徽标是**消歧工具**，不是「信息越全越好」。只在两条同时成立时才由**父组件**传：
    1. 这个列表真的会**跨市场混排**（同一屏出现 A 股 / 港股 / 美股 / 场外基金）；
    2. 读者靠本组件已有的字段（代码前缀、类型标签）**分不出来**。
  只做**交易所级**（沪 / 深 / 北 / 港 / 美）+ 场外 + 指数（「场内」不出徽标——有前缀的已显示沪/深/北，
  无前缀的场内标的是猜，不猜）：
  规则与判定顺序**唯一实现**在 `@/utils/marketBadge` 的 `marketBadgeOf`，
  本组件不自己算（`docs/spec/frontend-ui.md` §1.4：组件只负责展示，数据由父组件传入）。
  判不出就传空串（不渲染徽标）——**宁可没有，不要错标**。

  ⚠️ 不要按代码段推交易所（`004369` 场外裸码被推成 `SZ004369` 是实测踩过的坑，
  见 `backend/app/core/venues.py`）。只认**已带的**前缀（`SH`/`SZ`/`BJ`/`HK`）与
  父组件给的 `market` / `venue` / `assetType`。
  ⚠️ 单一品类的表（基金体检 / E 账户对账 / 经理任职基金 / 投顾成分基金 / 非投资资产表）
  **不要加**——单一市场里徽标只是噪声。已加 / 未加清单见 `docs/design/components.md`
  「ProductDisplay · 产品信息单元格」小节。
-->
<template>
  <div :class="['product-cell', { 'product-cell--compact': compact }]">
    <!-- 紧凑模式（数据密集表格专用）：两行「名称 / 代码 + 类型 + 附加信息」。
         注意「紧凑」= 两行紧凑，不是「单行压扁」：#1281 曾把名称、代码、类型、
         标签全塞进同一行（单行 20px），实测长名称被挤到只显示两三个字、完全不可读。
         现改为两行：名称独占一行（完整展示、溢出省略 + title 全名），
         代码 / 类型 / 标签 chips 走第二行弱化小字，行内容高度 42px
         （名称 20 + gap 2 + 元信息 20）。
         附加信息（如自选的标签 chips / 添加标签按钮）经 #meta 插槽注入第二行，
         避免在其它页面复制一套产品列结构。 -->
    <template v-if="compact">
      <!-- 名称行：与 #lead 插槽同排（名称前缀标签，如相关性表的 QDII）；
           不传 #lead 时与原来完全一致（只有一个名字节点） -->
      <div class="product-name-row">
        <slot name="lead" />
        <!-- 名称与 title 口径一致：均为 name || symbol || "--"，避免空值时悬停无提示 -->
        <span class="product-name" :title="name || symbol || '--'">
          {{ name || symbol || "--" }}
        </span>
      </div>
      <!-- 投顾组合等复合产品的分层信息行（平台 · 主理人 · 策略）：
           复合产品的元信息与普通标的的「代码/类型/标签」不是一个维度，混排会挤成一行；
           单独成行后普通标的仍保持两行结构，仅复合产品多一行（用户 2026-09-09 拍板的上/下分层） -->
      <div v-if="subMeta" class="product-submeta" :title="subMeta">
        {{ subMeta }}
      </div>
      <div class="product-meta-row">
        <!-- 市场徽标（交易所级）：由父组件按 @/utils/marketBadge 的判据算好后传入，
             空串即不渲染。放元信息行首位（不占名称行），与代码 / 类型同一弱化小字语言 -->
        <span v-if="badge" class="product-badge">{{ badge }}</span>
        <!-- 代码为空时不渲染无意义的 "#"，与显示值保持一致；
             codeVisible=false 时整段不渲染（投顾/经理类组合的 ZHxxxx 编码对用户
             无意义，用户 2026-09-09 拍板隐藏，识别信息由 subMeta 分层行承担）。
             经理内部编码（MGR_<hash>）即使宿主漏传 show-code 也由组件层兜底隐藏。 -->
        <span
          v-if="codeVisible"
          class="product-code-compact"
          :title="symbol || '--'"
        >
          {{ symbol ? `# ${symbol}` : "--" }}
        </span>
        <!-- 复制编码：通用能力，紧凑模式内跟在代码后；空编码不渲染。
             #meta 插槽的内容（标签 / 入口）在 flex 中收缩，复制按钮固定占位不被挤掉。 -->
        <CopyCodeButton v-if="codeVisible" :value="symbol" />
        <span v-if="typeLabel" class="product-type-compact">
          {{ typeLabel }}
        </span>
        <slot name="meta" />
      </div>
    </template>

    <!-- 默认两行模式：非数据密集页面（持仓/账本/清单明细等）沿用 -->
    <template v-else>
      <div class="product-name" :title="name || symbol || '--'">
        {{ name || symbol || "--" }}
      </div>
      <div class="product-code-row">
        <span v-if="badge" class="product-badge">{{ badge }}</span>
        <span v-if="codeVisible" class="product-code"
          ># {{ symbol || "--" }}</span
        >
        <CopyCodeButton v-if="codeVisible" :value="symbol" />
        <span v-if="typeLabel" class="type-tag-inline">
          {{ typeLabel }}
        </span>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import CopyCodeButton from "@/components/CopyCodeButton/index.vue";
import { isManagerSymbol } from "@/utils/productIdentity";

const props = defineProps({
  /** 持仓名称，如 "金地集团" */
  name: { type: String, default: "" },
  /** 资产代码，如 "SH600383" */
  symbol: { type: String, default: "" },
  /** 资产类型中文标签，如 "股票"、"基金" */
  typeLabel: { type: String, default: "" },
  /**
   * 紧凑模式：名称一行 + 「# 代码 / 类型 / #meta 插槽」一行的两行紧凑结构，
   * 用于数据密集表格（自选）。默认 false，保持其余复用方（探市/持仓明细/账本明细/清单）
   * 原两行布局不受影响。
   */
  compact: { type: Boolean, default: false },
  /**
   * 复合产品分层信息行（仅 compact 模式）：如投顾组合的「且慢 · 张三 · 均衡」。
   * 非空时在名称行与元信息行之间渲染第三行；普通标的传空即不渲染，布局不变。
   */
  subMeta: { type: String, default: "" },
  /**
   * 是否显示代码段（`# ZHxxxx`）。组合类标的（投顾组合/基金经理）的平台编码
   * 对用户无意义，传 false 隐藏整段；股票/ETF/指数等保留默认 true。
   */
  showCode: { type: Boolean, default: true },
  /**
   * 市场徽标文案（交易所级）：沪 / 深 / 北 / 港 / 美 / 场内 / 场外 / 指数。
   *
   * **默认空串 = 不渲染**。加不加由父组件按顶部「徽标评判标准」自己判断，
   * 取值统一走 `@/utils/marketBadge` 的 `marketBadgeOf`（唯一实现，别在调用点手写
   * 「以 SH 开头就写沪」这类推断——那会把「不猜交易所」的红线重新打开）。
   */
  badge: { type: String, default: "" }
});

/**
 * 代码段 / 复制按钮是否上屏（组件层兜底）。
 *
 * 即使宿主忘了传 `show-code`（默认 true），也**不得**把经理内部编码
 * （`MGR_<hash>`，命名空间前缀 + 哈希，对用户无意义）渲染出来——
 * 判据走 `@/utils/productIdentity` 的 `isManagerSymbol`（唯一实现）。
 * 股票 / 基金 / 投顾代码行为不变（投顾组合仍由宿主传 show-code 隐藏）。
 */
const codeVisible = computed(
  () => props.showCode && !isManagerSymbol(props.symbol)
);
</script>

<style scoped>
.product-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  line-height: 1.3;
  cursor: pointer; /* 增加鼠标手型提示，暗示可点击 */
}

/* 名称单行截断：配合 el-table-column 的 show-overflow-tooltip，
   名称超宽时显示省略号、hover 出完整名称（tooltip 只对单行文本生效） */
.product-name {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
  white-space: nowrap;
}

.product-code-row {
  display: flex;
  gap: 6px;
  align-items: center;
}

.product-code {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* ── 紧凑模式（数据密集表格）：名称一行 + 元信息（代码/类型/插槽）一行 ──
   行内容 42px = 名称 20 + gap 2 + 元信息 20；配合单元格 6px 上下 padding 落在 54px
   （自选页行高基线，见 design.md「Table · 行高例外」），是旧三行式（约 78px）的七成。
   多出来的高度换回「名称完整可读 + 标签文字可见」，是 #1281 两轮实测后确认的取舍。
   名称靠 min-width:0 + ellipsis 截断，溢出由 title 兜全名（表格列不再用
   show-overflow-tooltip：EP 会给单元格加 white-space:nowrap，会把两行结构压回一行）。 */
.product-cell--compact {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  cursor: default;
}

/* 名称行：承载 #lead 前缀标签与名称本体；不传标签时退化成单个名字 */
.product-cell--compact .product-name-row {
  display: flex;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
}

.product-cell--compact .product-name-row .product-name {
  flex: 1;
  min-width: 0;
}

.product-cell--compact .product-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 500;
  line-height: 20px;
  color: var(--text-primary);
  white-space: nowrap;
}

/* 复合产品分层信息行（subMeta，如投顾组合「且慢 · 张三 · 均衡」）：
   16px 高弱化小字，单行省略 + title 兜全名；普通标的 subMeta 为空不渲染，不占行高 */
.product-cell--compact .product-submeta {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-label);
  line-height: 16px;
  color: var(--text-secondary);
  white-space: nowrap;
}

/* 元信息行：代码 + 类型 + 外部注入内容（标签 chips / 添加标签按钮）统一 20px 高，不撑高行。
   overflow/nowrap 兜底：列宽固定（自选 232px）时插槽内容（多标签 + 「＋ 标签」）
   不得溢出到相邻列，也不得挤压代码与类型 */
.product-meta-row {
  display: flex;
  gap: 6px;
  align-items: center;
  min-width: 0;
  height: 20px;
  overflow: hidden;
  white-space: nowrap;
}

/* #meta 插槽（标签 chips / 编辑入口）是唯一可收缩区：
   复制按钮与代码/类型 shrink-0 固定占位，窄列时先折叠标签而不是挤掉复制入口 */
.product-meta-row > :deep(:last-child) {
  min-width: 0;
}

.product-code-compact {
  flex-shrink: 0;
  font-family: var(--font-number);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 20px;
  color: var(--text-tertiary-ink);
}

/* 类型以弱化小字呈现（非色块）：既不占行高，也避免「仅靠颜色传意」 */
.product-type-compact {
  flex-shrink: 0;
  padding: 0 4px;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-tertiary-ink);
  background-color: var(--bg-soft);
  border-radius: var(--radius-sm);
}

/* 市场徽标：与类型标签同规格的弱化小字（非色块，避免「仅靠颜色传意」）。
   交易所级短文案（沪/深/北/港/美/场内/场外），不参与截断优先级（flex-shrink: 0） */
.product-badge {
  flex-shrink: 0;
  height: 20px;
  padding: 0 4px;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-secondary);
  background-color: var(--bg-soft);
  border-radius: var(--radius-xs);
}

/* 类型标签样式优化 */
.type-tag-inline {
  height: 20px;
  padding: 0 8px;
  font-size: var(--text-label);
  line-height: 20px;
  color: var(--text-secondary);
  background-color: var(--bg-page);
  border: 1px solid var(--border-default); /* 加个极细的边框，更有质感 */
  border-radius: 8px;
}
</style>
