<!--
  行为画像卡（家庭级 · 全量口径）：从策略诊断卡独立出来，与目标配比并排成 7:5 工作区。

  数据源恒为 `behavior.summary`，不接收筛选结果——这些指标与策略无关，
  若随勾选上下跳，用户无法解释它为什么变了。
  加载 / 失败 / 无可统计记录 / 数据四态互斥：失败与空态都不显示 0。
-->
<template>
  <div class="behavior-profile-card">
    <SectionHeader
      title="行为画像"
      info="行为画像只统计你自己的历史交易，与策略规则无关。"
      info-label="行为画像口径说明"
    />
    <CardBlock>
      <p v-if="loading" class="behavior-profile-card__hint" role="status">
        {{ EMPTY_TEXTS.behaviorLoading }}
      </p>
      <p v-else-if="error" class="behavior-profile-card__hint" role="alert">
        {{ EMPTY_TEXTS.behaviorError }}
      </p>
      <p v-else-if="empty" class="behavior-profile-card__hint">
        {{ EMPTY_TEXTS.behaviorEmpty }}
      </p>
      <BehaviorOverviewBar v-else :summary="behavior?.summary ?? null" />
    </CardBlock>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { BehaviorData } from "@/api/strategyEngine";
import BehaviorOverviewBar from "./BehaviorOverviewBar.vue";
import { EMPTY_TEXTS } from "./diagnosisModel";

defineOptions({ name: "BehaviorProfileCard" });

const props = withDefaults(
  defineProps<{
    behavior?: BehaviorData | null;
    /** 首次加载中（行为画像已有数据后不再随筛选请求切回加载态） */
    loading?: boolean;
    /** 行为画像单独失败：与诊断信号互不阻断 */
    error?: boolean;
  }>(),
  { behavior: null, loading: false, error: false }
);

const empty = computed(
  () => !props.behavior?.summary || props.behavior.summary.symbol_count <= 0
);
</script>

<style lang="scss" scoped>
.behavior-profile-card {
  display: flex;
  flex-direction: column;

  &__hint {
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }
}
</style>
