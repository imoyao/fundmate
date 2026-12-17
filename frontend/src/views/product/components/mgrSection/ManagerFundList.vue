<script setup lang="ts">
import { computed } from "vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import type { ManagerProfileResult } from "@/api/products";
import { productRoute } from "@/utils/productIdentity";
import { fundsTruncated, tenureSpan } from "./mgrModel";

/**
 * 任职基金列表（#980 拆分，2026-12-17 重设计）。
 *
 * 两条口径不能改：
 * - 在任标记以 F10 任期为准（`is_active`）：东财全量表把已卸任者仍列为现任，
 *   直接信它会给用户「此人还在管这只」的错觉；
 * - 任期跨度空起始日整段不渲染，不显示「— ~ —」。
 *
 * 重设计（方案 v5 §5.2 / §5.5）：
 * - 基金名用 ProductDisplay 统一口径展示，并可跳基金详情（双向联动的一环）；
 * - **不显示代表作 badge**：`is_classic` 实测真实基金零标记（仅测试数据有），
 *   显示它会是假绿；代表作口径未定，降级为技术债（§4.0 / §7）。
 */
const props = defineProps<{
  profile: ManagerProfileResult;
}>();

const truncated = computed(() => fundsTruncated(props.profile));
</script>

<template>
  <div v-if="profile.funds.length" class="mgr-section__funds">
    <h4 class="mgr-section__subtitle">任职基金</h4>
    <ul class="mgr-section__fund-list">
      <li
        v-for="f in profile.funds"
        :key="f.fund_code"
        class="mgr-section__fund-item"
      >
        <RouterLink
          class="mgr-section__fund-link"
          :to="productRoute({ assetType: 'fund', symbol: f.fund_code })"
        >
          <ProductDisplay
            :name="f.name"
            :symbol="f.fund_code"
            type-label="基金"
            compact
          />
        </RouterLink>
        <span class="mgr-section__fund-meta">
          <!-- 任期跨度：起始 ~ 结束（在任则到今天）。空值不渲染，不显示「— ~ —」 -->
          <span v-if="f.start_date" class="mgr-section__fund-tenure">
            {{ tenureSpan(f.start_date, f.end_date) }}
          </span>
          <span v-if="f.tenure_display" class="mgr-section__fund-tenure-length">
            {{ f.tenure_display.text }}
          </span>
          <!-- 在任标记以 F10 任期为准：东财全量表把已卸任者仍列为现任 -->
          <span
            v-if="!f.is_active"
            class="mgr-section__badge mgr-section__badge--muted"
          >
            已卸任
          </span>
        </span>
      </li>
    </ul>
    <p v-if="truncated" class="mgr-section__note">
      共 {{ profile.fund_count }} 只，当前仅显示前
      {{ profile.funds.length }} 只。
    </p>
  </div>
  <p v-else class="mgr-section__hint">暂无关联的任职基金</p>
</template>

<style lang="scss" scoped>
@use "./mgr-base";
</style>
