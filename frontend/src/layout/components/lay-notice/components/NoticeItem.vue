<script setup lang="ts">
// 消息列表项：**两行，只有标题与一句话摘要**。
//
// 刻意删掉的两个东西（2026-12-14 用户实测反馈「hover 之后消息叠消息」）：
// 1. 原来的两个 `el-tooltip`：列表已经显示两行正文，hover 再弹一次完整 body（后端上限
//    500 字），同一段话在 330px 的面板里出现两遍并盖住下面三条。全文只在详情/落地页看。
// 2. 原来的 `hoverDescription()`：每次 hover 往 body 插临时 span 量文本宽度再删掉，
//    是纯粹的性能噪音。
//
// 标题被截断时用原生 `title` 属性给全文：浏览器 tooltip 是单行、不叠卡片，
// 不会再出现「消息叠消息」。
//
// `data-testid="notice-entry"`：e2e 的定位锚点（#3783）。类名会随样式重构改，
// 上一次就因为沿用类名定位而整条用例恒红——锚点只此一处，改样式不用跟着动。
import { computed, PropType } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import CheckIcon from "~icons/ep/check";
import { ListItem } from "@/utils/notificationDisplay";

const props = defineProps({
  noticeItem: {
    type: Object as PropType<ListItem>,
    required: true
  }
});

// 本组件只报意图，不发请求：同一个浮层里若有多个组件各写一份乐观更新与回滚，
// 状态无从收敛（已读状态由上层统一持有）。
const emit = defineEmits<{ open: []; read: [] }>();

/** 折叠角标：一条代表 N 条时显示 +（N-1） */
const folded = computed(() =>
  Math.max(0, (props.noticeItem.collapseCount ?? 1) - 1)
);
</script>

<template>
  <div
    class="notice-item"
    data-testid="notice-entry"
    role="button"
    tabindex="0"
    @click="emit('open')"
    @keydown.enter.prevent="emit('open')"
    @keydown.space.prevent="emit('open')"
  >
    <div class="notice-item__body">
      <div class="notice-item__head">
        <span
          v-if="!noticeItem.isRead"
          class="notice-item__dot"
          :class="`is-${noticeItem.kind}`"
          aria-label="未读"
        />
        <span
          class="notice-item__title"
          :class="{ 'is-read': noticeItem.isRead }"
          :title="noticeItem.title"
        >
          {{ noticeItem.title }}
        </span>
        <span v-if="folded > 0" class="notice-item__fold">+{{ folded }}</span>
      </div>
      <p v-if="noticeItem.description" class="notice-item__preview">
        {{ noticeItem.description }}
      </p>
    </div>

    <div class="notice-item__side">
      <span class="notice-item__time">{{ noticeItem.shortTime }}</span>
      <button
        v-if="!noticeItem.isRead && noticeItem.kind !== 'todo'"
        type="button"
        class="notice-item__read"
        title="标为已读"
        aria-label="标为已读"
        @click.stop="emit('read')"
      >
        <IconifyIconOffline :icon="CheckIcon" />
      </button>
    </div>
  </div>
</template>

<style lang="scss" scoped>
.notice-item {
  display: flex;
  gap: var(--space-2);
  align-items: flex-start;
  padding: 7px 0;
  cursor: pointer;
  border-bottom: 1px solid var(--border-light);

  &:hover {
    background-color: var(--bg-soft);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }

  &__body {
    flex: 1;
    min-width: 0;
  }

  &__head {
    display: flex;
    gap: 6px;
    align-items: center;
  }

  /* 未读圆点：待办用告警色（要动手），提醒用品牌色（知道即可）。
     颜色不是唯一区分——待办永远在「待办」段里。 */
  &__dot {
    flex: none;
    width: 6px;
    height: 6px;
    background: var(--brand-700);
    border-radius: var(--radius-pill);
  }

  &__dot.is-todo {
    background: var(--color-warning);
  }

  &__title {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--text-small);
    font-weight: 500;
    color: var(--text-primary);
    white-space: nowrap;
  }

  /* 已读整体降一档，让未读在有限高度里先被看见 */
  &__title.is-read {
    font-weight: 400;
    color: var(--text-secondary);
  }

  &__fold {
    flex: none;
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
  }

  &__preview {
    margin: 2px 0 0 13px;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--text-label);
    line-height: 1.5;
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  &__side {
    display: flex;
    flex: none;
    flex-direction: column;
    gap: 4px;
    align-items: flex-end;
  }

  &__time {
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  /* 已读按钮 hover 才出现：常驻会让每条都多一个可点目标，阅读时反而更吵。
     focus 时也显示，保证键盘可达。 */
  &__read {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 20px;
    height: 20px;
    padding: 0;
    font-size: var(--text-label);
    color: var(--text-secondary);
    cursor: pointer;
    background: var(--bg-page);
    border: 1px solid var(--border-light);
    border-radius: var(--radius-sm);
    opacity: 0;
  }

  &:hover &__read,
  &__read:focus-visible {
    opacity: 1;
  }

  &__read:hover {
    color: var(--brand-ink);
    border-color: var(--brand-700);
  }
}
</style>
