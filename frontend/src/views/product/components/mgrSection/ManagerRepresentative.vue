<script setup lang="ts">
import { computed } from "vue";
import { RouterLink } from "vue-router";
import { productRoute } from "@/utils/productIdentity";
import type { ManagerRepresentative } from "@/api/products";
import {
  REPRESENTATIVE_TIP,
  representativeAnnualizedText,
  representativeTip
} from "./mgrModel";

/**
 * 经理代表作（#1864 · owner 2026-12-21 拍板口径）。
 *
 * 标题保留「代表作」三个字（owner 2026-12-22 纠偏：这三个字要显示）；
 * 「无论理代表作」的口径原文不进页面正文，只放 `basis` 进标题旁问号悬停——
 * 用户明确说过页面上解释性文字太多（「不要 A=B+C 这种解释」）。
 *
 * `representative` 为 null（无合格在任段）时整块不渲染——不写「—」、不硬凑一只。
 */
const props = defineProps<{
  representative: ManagerRepresentative | null;
}>();

const annualized = computed(() =>
  representativeAnnualizedText(props.representative?.annualized_return ?? null)
);
const annualizedColor = computed(() => {
  const v = props.representative?.annualized_return;
  if (v == null) return undefined;
  return v >= 0 ? "var(--color-rise-ink)" : "var(--color-fall-ink)";
});

const tenureText = computed(() => {
  const days = props.representative?.tenure_days ?? 0;
  if (!days) return undefined;
  const years = Math.floor(days / 365);
  return years >= 1 ? `任期 ${years} 年` : `任期 ${days} 天`;
});

/** 悬停提示：术语「代表作」+ 后端下发的 basis 原文（口径只一处实现），缺失时退回前端短句。 */
const tip = computed(() =>
  representativeTip(props.representative?.basis || REPRESENTATIVE_TIP)
);
</script>

<template>
  <section v-if="representative" class="mgr-section__representative">
    <h4 class="mgr-section__subtitle mgr-section__reptitle">
      代表作
      <el-tooltip :content="tip" placement="top" :trigger="['hover', 'focus']">
        <span
          class="mgr-section__rep-tip"
          tabindex="0"
          role="img"
          :aria-label="tip"
        >
          <IconifyIconOffline icon="ep:question-filled" />
        </span>
      </el-tooltip>
    </h4>
    <div class="mgr-section__rep-row">
      <RouterLink
        class="mgr-section__fund-link"
        :to="
          productRoute({ assetType: 'fund', symbol: representative.fund_code })
        "
      >
        {{ representative.fund_name || representative.fund_code }}
      </RouterLink>
      <span
        v-if="representative.fund_type"
        class="mgr-section__badge mgr-section__badge--muted"
      >
        {{ representative.fund_type }}
      </span>
      <span v-if="representative.is_co_managed" class="mgr-section__rep-meta">
        共管
      </span>
      <span v-if="tenureText" class="mgr-section__rep-meta">{{
        tenureText
      }}</span>
      <span
        v-if="annualized"
        class="mgr-section__rep-meta"
        :style="annualizedColor ? { color: annualizedColor } : undefined"
      >
        任期年化 {{ annualized }}
      </span>
    </div>
  </section>
</template>

<style lang="scss" scoped>
@use "./mgr-base";
</style>
