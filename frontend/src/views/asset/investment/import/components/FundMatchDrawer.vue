<!-- frontend/src/views/asset/investment/import/components/FundMatchDrawer.vue -->
<template>
  <!-- 开关必须是真 v-model（#3624）：旧写法是「只读 visible prop + 转发 update:modelValue」，
       父级只绑 :visible、没人接事件 ⇒ 抽屉自己关了、父级 showMatchDrawer 仍停在 true，
       再点按钮赋的还是 true，值没变化就不触发更新——关过一次就永远打不开。 -->
  <el-drawer
    v-model="modelValue"
    :title="DRAWER_TITLE"
    size="540px"
    direction="rtl"
    destroy-on-close
  >
    <div class="fund-match-body">
      <p class="match-desc">
        {{ DRAWER_DESC }}
      </p>

      <FundMatchCard
        v-for="card in cardViews"
        :key="card.name"
        :card="card"
        @search="keyword => searchFund(keyword, card.name)"
        @apply="code => applyMatch(card.name, code)"
        @rebind="startRebind(card.name)"
        @clear="clearMatch(card.name)"
        @open-manual="openManual(card.name)"
        @open-portfolio="openPortfolioManual(card.name)"
        @cancel-manual="closeManual(card.name)"
        @confirm-manual="confirmManual(card.name)"
        @update:manual-code="value => setManualInput(card.name, value)"
      />

      <div v-if="allMatched" class="all-matched-tip">
        <SoftBanner variant="success" icon="ep:circle-check-filled" dense>
          本次缺码已全部匹配，请核对代码后关闭
        </SoftBanner>
      </div>
      <!-- 未全部匹配时常驻：把「不填」的真实后果说在前面，而不是让用户以为只是少几个标记 -->
      <p v-else class="match-skip-hint">
        {{ UNMATCHED_SKIP_HINT }}
      </p>
    </div>

    <!-- 不自动关闭：一批缺码里总有搜不到、要手填的产品，一次补不完是常态；
         自动关会把「还没处理完」的卡片连同入口一起收走（#3625） -->
    <template #footer>
      <div class="match-footer">
        <span class="match-footer-hint">
          {{
            unmatchedCount > 0
              ? `还有 ${unmatchedCount} 只未匹配，可稍后回来继续`
              : "已全部匹配，可核对后关闭"
          }}
        </span>
        <el-button size="small" type="primary" @click="modelValue = false">
          完成
        </el-button>
      </div>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import SoftBanner from "@/components/SoftBanner/index.vue";

import FundMatchCard from "./FundMatchCard.vue";
import {
  DRAWER_DESC,
  DRAWER_TITLE,
  UNMATCHED_SKIP_HINT
} from "../composables/matchHints";
import {
  useFundMatchDrawer,
  type MissingItem
} from "../composables/useFundMatchDrawer";
import type { PreviewRow } from "../composables/previewRow";

const props = defineProps<{
  missingFundNames: MissingItem[];
  previewData: PreviewRow[];
}>();

const emit = defineEmits<{
  "match-complete": [];
}>();

/**
 * 抽屉开关。用 `defineModel` 而不是 `visible` prop + 转发事件：
 * 关闭动作（X / 遮罩 / ESC / 匹配完自动关）必须能写回父级状态，
 * 否则父级一直以为抽屉是开的，下次点击赋同一个 true = 无变化 = 打不开（#3624）。
 */
const modelValue = defineModel<boolean>({ required: true });

// 状态机只有一份（composable），本组件只负责布局与转发
const {
  allMatched,
  unmatchedCount,
  cardViews,
  searchFund,
  applyMatch,
  confirmManual,
  startRebind,
  openManual,
  openPortfolioManual,
  closeManual,
  setManualInput,
  clearMatch
} = useFundMatchDrawer({
  missingFundNames: () => props.missingFundNames,
  previewData: () => props.previewData,
  onChanged: () => emit("match-complete"),
  isOpen: () => modelValue.value
});
</script>

<style scoped>
.fund-match-body {
  padding: 0 4px;
}

.match-desc {
  margin-bottom: 20px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

/* 未全部匹配时常驻的后果说明：中性色，不与错误提示抢注意力 */
.match-skip-hint {
  margin: 16px 2px 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.match-footer {
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
}

.match-footer-hint {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.all-matched-tip {
  margin-top: 12px;
}
</style>
