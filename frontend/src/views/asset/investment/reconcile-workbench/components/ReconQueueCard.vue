<template>
  <!--
    一条待办 = 一件用户能动手处理的事。可见文本全部来自 utils/reconDisplay.ts 的
    翻译层：没有英文枚举、ISO 时间戳、复合主键和内部 ID。
    来源域只作右上角小标签，不再是导航维度。
    卡片按展示分段（segmentOf）着色：ready 用绿色安全感信号。
  -->
  <li
    class="recon-queue__item"
    :class="[`recon-queue__item--${segment}`, { 'is-active': active }]"
    :aria-current="active ? 'true' : undefined"
  >
    <div class="recon-queue__top">
      <div class="recon-queue__head">
        <!-- 产品类待办统一走全站唯一的 ProductDisplay；无产品身份的域（账本/入口）退回标题按钮。
             recon-symbol-allow：symbol 只作代码展示，标题口径与 reconDisplay 一致。 -->
        <button
          v-if="!item.productSymbol"
          type="button"
          class="recon-queue__title"
          @click="emit('open', item)"
        >
          {{ item.title }}
        </button>
        <button
          v-else
          type="button"
          class="recon-queue__title recon-queue__title--product"
          @click="emit('open', item)"
        >
          <!-- recon-symbol-allow -->
          <ProductDisplay
            :name="item.productName || ''"
            :symbol="item.productSymbol"
          />
        </button>
        <span class="recon-queue__source">{{ item.sourceLabel }}</span>
        <span class="recon-queue__state" :class="`is-${segment}`">
          {{ stateLabel }}
        </span>
        <!-- 完整口径直接跟在状态标签后面，hover / 聚焦才展开；卡片正文不再挂问号 -->
        <el-tooltip
          v-if="item.tip"
          placement="top"
          :popper-class="tipPopperClass"
          :trigger="['hover', 'focus']"
        >
          <span
            class="recon-queue__tip-trigger"
            tabindex="0"
            role="img"
            aria-label="查看说明"
          >
            <IconifyIconOffline icon="ep:question-filled" />
          </span>
          <template #content>{{ item.tip }}</template>
        </el-tooltip>
      </div>
      <span v-if="item.count > 0" class="recon-queue__count">
        涉及 {{ item.count }} 条
      </span>
    </div>

    <div v-if="item.summary" class="recon-queue__summary">
      {{ item.summary }}
    </div>

    <ul v-if="item.facts.length" class="recon-queue__facts">
      <li v-for="(fact, i) in item.facts" :key="`${i}-${fact}`">{{ fact }}</li>
    </ul>

    <div class="recon-queue__foot">
      <!-- 通用行动指引（scope=drawer）只在抽屉说；卡片上不重复。
           判据在 reconQueue.ts 构建时标一次，这里只读（评审稿 §2.2）。 -->
      <span v-if="item.stateReasonScope === 'both'" class="recon-queue__reason">
        {{ item.stateReason }}
      </span>
      <el-button
        v-if="item.actionLabel"
        size="small"
        type="primary"
        plain
        @click="emit('open', item)"
      >
        {{ item.actionLabel }}
      </el-button>
    </div>
  </li>
</template>

<script setup lang="ts">
import { computed } from "vue";
import ProductDisplay from "@/components/ProductDisplay/index.vue";
import { tipPopperClass } from "@/utils/tooltipText";
import { RECON_QUEUE_SEGMENTS } from "../constants/reconTasks";
import { segmentOf, type ReconQueueItem } from "../utils/reconQueue";

defineOptions({ name: "ReconQueueCard" });

const props = defineProps<{
  item: ReconQueueItem;
  active: boolean;
}>();

const emit = defineEmits<{
  open: [item: ReconQueueItem];
}>();

const segment = computed(() => segmentOf(props.item));

const stateLabel = computed(
  () =>
    RECON_QUEUE_SEGMENTS.find(s => s.value === segment.value)?.label ?? "待办"
);
</script>

<style scoped>
.recon-queue__item {
  padding: var(--space-compact) var(--space-standard);
  list-style: none;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-raised);
  transition: border-color 0.15s ease;
}

.recon-queue__item:hover {
  border-color: var(--border-default);
}

.recon-queue__item.is-active {
  border-color: var(--brand-300);
}

/* ready：绿色安全感信号（待确认 = 系统已算清，只差确认） */
.recon-queue__item--ready {
  border-color: color-mix(
    in srgb,
    var(--color-success) 45%,
    var(--border-light)
  );
  border-left: 3px solid var(--color-success);
}

.recon-queue__top {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
}

.recon-queue__head {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  min-width: 0;
}

.recon-queue__title {
  padding: 0;
  font-family: var(--font-ui);
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  background: transparent;
  border: none;
}

.recon-queue__title:hover {
  color: var(--brand-ink);
}

.recon-queue__title:focus-visible {
  outline: none;
  border-radius: var(--radius-sm);
  box-shadow: var(--focus-ring);
}

.recon-queue__source,
.recon-queue__state,
.recon-queue__count {
  padding: 2px 8px;
  font-size: var(--text-label);
  line-height: 1.5;
  border-radius: var(--radius-pill);
}

.recon-queue__source {
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
}

.recon-queue__state {
  color: var(--text-secondary);
  background: var(--bg-soft);
}

.recon-queue__state.is-ready {
  color: var(--color-success-ink);
  background: var(--color-success-20);
}

.recon-queue__state.is-judge {
  color: var(--brand-ink);
  background: var(--brand-100);
}

.recon-queue__state.is-done {
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
}

.recon-queue__count {
  flex: none;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.recon-queue__summary {
  margin: 10px 0 8px;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
}

.recon-queue__tip-trigger {
  display: inline-flex;
  flex: none;
  align-items: center;
  margin-left: -4px;
  color: var(--text-tertiary-ink);
  cursor: help;
}

.recon-queue__tip-trigger:focus-visible {
  border-radius: var(--radius-sm);
  box-shadow: var(--focus-ring);
}

.recon-queue__facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0;
  margin: 0 0 10px;
  list-style: none;
}

.recon-queue__facts li {
  padding: 2px 8px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
}

.recon-queue__foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  justify-content: flex-end;
}

.recon-queue__reason {
  flex: 1 1 auto;
  min-width: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
