<!--
  ProductAskButton · 产品详情页页头右上角的「问这个」入口（2026-12-25）。

  ## 为什么移到页头右上角
  此前「问这个」挂在经理卡身份行、紧贴「基金公司」文字（ManagerIdentity.vue），
  用户会把它读成「问这家基金公司」——入口的指向被相邻文案劫持了。移到页头
  `#action` 槽后，它与「已关注 / 设提醒 / 对比 / 目录」并列，是页面级操作，
  指向的是**页头标题这个标的本身**（产品名 / 经理名），歧义消除。

  ## 覆盖所有品类
  页头入口对所有产品详情页品类都渲染（fund / stock / manager / portfolio /
  etf / index / bond）：query 带上 `asset_type`，接收端按品类定制问句，让后端
  Agent 自主选到对应工具（基金净值/诊断、经理任期收益、投顾调仓、股票财报、
  ETF 跟踪、指数估值、可转债条款）。前端不硬编码工具名。

  ## 直接作答，不是长思考
  query 带 `auto=1`：接收端预填后自动发送，且强制 `thinking=fast`（禁深度思考，
  首字 1~2 秒），不改用户全局深度思考偏好。行内入口（自选 / 持仓）不带 auto，
  仍保持「只预填、用户可改再发」的既有约定。
-->
<script setup lang="ts">
import { useRouter } from "vue-router";
import type { ProductResolveResult } from "@/api/products/resolve";
import { agentAskQuery } from "@/utils/agentAsk";

defineOptions({ name: "ProductAskButton" });

const props = defineProps<{
  product: ProductResolveResult;
}>();

const router = useRouter();

/** 携带标的上下文跳账本精灵页，接收端按 auto=1 直接作答 */
function askAboutProduct(): void {
  router.push({
    name: "AgentChat",
    query: agentAskQuery({
      symbol: props.product.symbol,
      name: props.product.display_name || props.product.symbol,
      from: "detail",
      assetType: props.product.asset_type,
      autoSend: true
    })
  });
}
</script>

<template>
  <el-button
    size="small"
    text
    class="product-ask-btn"
    :aria-label="`问这个：${product.display_name || product.symbol}`"
    @click="askAboutProduct"
  >
    <IconifyIconOffline icon="ep:chat-dot-square" class="mr-1" />
    问这个
  </el-button>
</template>

<style scoped>
/* 与页头其余操作（已关注 / 设提醒）同一视觉层级：品牌文字级 + 文字按钮，
   不抢主标题，也不用实心胶囊把「问这个」伪装成主 CTA。 */
.product-ask-btn {
  color: var(--brand-ink);
}
</style>
