<!--
  消息中心 · /notifications（docs/design/notifications-ia.md §7.3）

  单栏列表页，**没有右侧详情面板**：一条消息的详情就是它自己的落地页
  （策略配置 / 对账中心 / 自选），再排一次版只是多一层。
  它存在的理由：浮层只放得下 6 条、归档要有地方查、落地页返回要有稳定 URL。
-->
<template>
  <div class="notice-page">
    <header class="notice-page__head">
      <h1 class="notice-page__title">消息</h1>
      <!-- 页头三颗（源 CNB #1684 三轮 / ui-ux 系统性意见第 5 条）此前是
           `.notice-page__action`：`background:none; border:none; padding:0` ——
           正是 owner 圈红的那句「不点击谁能知道这是按钮」。改成带描边的次级按钮
           + SVG 图标（图标装饰，`aria-hidden`；文字本身即可访问名）。
           窄屏允许换行，不横向滚动。 -->
      <div class="notice-page__head-actions">
        <el-button
          v-if="readableCount > 0"
          class="notice-page__action"
          @click="onReadAll"
        >
          <IconifyIconOffline
            icon="ep:finished"
            class="mr-1"
            aria-hidden="true"
          />
          {{ readAllLabel }}
        </el-button>
        <el-button class="notice-page__action" @click="goAlertCenter">
          <IconifyIconOffline icon="ep:bell" class="mr-1" aria-hidden="true" />
          提醒中心
        </el-button>
        <el-button class="notice-page__action" @click="goSettings">
          <IconifyIconOffline
            icon="ep:setting"
            class="mr-1"
            aria-hidden="true"
          />
          消息设置
        </el-button>
      </div>
    </header>

    <NotificationSignalBlock class="notice-page__signals" />

    <div class="notice-page__segments">
      <SegmentedControl v-model="activeKey" :options="segmentOptions" block />
    </div>

    <p v-if="loading" class="notice-page__state" role="status">消息加载中…</p>
    <div v-else-if="error" class="notice-page__state" role="alert">
      <span>暂时无法加载消息</span>
      <el-button class="notice-page__action" @click="fetchList">
        重试
      </el-button>
    </div>
    <template v-else>
      <ul v-if="visible.length" class="notice-list">
        <li
          v-for="item in visible"
          :id="`notice-row-${item.id}`"
          :key="item.id"
          class="notice-row"
          :class="{ 'is-focus': item.id === focusId }"
          role="button"
          tabindex="0"
          :title="item.actionLabel"
          @click="onOpen(item)"
          @keydown.enter.prevent="onOpen(item)"
        >
          <span
            class="notice-row__dot"
            :class="[`is-${item.kind}`, { 'is-hidden': item.isRead }]"
            aria-hidden="true"
          />
          <div class="notice-row__main">
            <p class="notice-row__title" :class="{ 'is-read': item.isRead }">
              {{ item.title }}
              <span v-if="item.collapseCount > 1" class="notice-row__fold">
                已折叠 {{ item.collapseCount }} 次
              </span>
            </p>
            <p v-if="item.description" class="notice-row__preview">
              {{ item.description }}
            </p>
          </div>
          <span class="notice-row__time">{{ item.shortTime }}</span>
          <!-- 待办不给「已读」：点开只是去了现场，事情还没做完。 -->
          <button
            v-if="!item.isRead && item.kind === 'fyi'"
            type="button"
            class="notice-row__read"
            title="标为已读"
            aria-label="标为已读"
            @click.stop="markRead(item)"
          >
            <IconifyIconOffline :icon="CheckIcon" />
            <span>标为已读</span>
          </button>
        </li>
      </ul>
      <p v-else class="notice-page__state">{{ activeSegment.emptyText }}</p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from "vue-router";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import CheckIcon from "~icons/ep/check";
import { useNotificationCenter } from "./composables/useNotificationCenter";
import NotificationSignalBlock from "./components/NotificationSignalBlock.vue";

defineOptions({ name: "Notifications" });

const router = useRouter();
const goSettings = () => {
  void router.push("/settings/notifications");
};
/** 提醒中心（源 CNB #1684 二轮）：用户「提醒中心页没有入口吗」——消息中心是最自然的落点 */
const goAlertCenter = () => {
  void router.push("/asset/alert-center");
};

const {
  loading,
  error,
  activeKey,
  focusId,
  segmentOptions,
  activeSegment,
  visible,
  readableCount,
  readAllLabel,
  fetchList,
  markRead,
  onOpen,
  onReadAll
} = useNotificationCenter();
</script>

<style lang="scss" scoped>
.notice-page {
  max-width: 720px;
  padding: var(--space-6) var(--space-standard) var(--space-12);
  margin: 0 auto;

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    justify-content: space-between;
    margin-bottom: var(--space-4);
  }

  /* 三颗次级按钮：窄屏换行，不横向滚动 */
  &__head-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    justify-content: flex-end;
  }

  &__title {
    font-size: var(--text-title);
    font-weight: 500;
    color: var(--text-primary);
  }

  &__signals {
    margin-bottom: var(--space-3);
  }

  &__segments {
    margin-bottom: var(--space-3);
  }

  /* 页头按钮不再自绘：走 el-button 的描边次级态（--radius-sm / 6px 圆角、
     有边框有底色），这里只补两处不便由 EP 表达的东西。
     `--el-button-border-color` 用 --border-default（比 EP 默认更贴暖色主题）。 */
  &__action {
    --el-button-border-color: var(--border-default);
    --el-button-hover-border-color: var(--brand-700);
  }

  &__action + &__action {
    margin-left: 0;
  }

  &__state {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    justify-content: center;
    padding: var(--space-loose) 0;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
  }
}

.notice-list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.notice-row {
  position: relative;
  display: grid;
  grid-template-columns: 8px minmax(0, 1fr) auto 88px;
  gap: var(--space-2);
  align-items: center;
  min-height: 56px;
  padding: var(--space-2);
  cursor: pointer;
  border-bottom: 1px solid var(--border-light);
  transition: background-color 0.15s ease;

  &:hover {
    background-color: var(--bg-soft);
  }

  &:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }

  /* 从消息深链进来时高亮 1.2s：用户要知道「刚才说的是哪一条」。
     左侧竖条是位置指示，不用整块品牌底色（--brand-100 已移除）。 */
  &.is-focus {
    background-color: var(--bg-soft);

    &::before {
      position: absolute;
      top: 0;
      bottom: 0;
      left: 0;
      width: 2px;
      content: "";
      background: var(--brand-700);
    }
  }

  &__dot {
    align-self: start;
    width: 6px;
    height: 6px;
    margin-top: 7px;
    background: var(--brand-700);
    border-radius: var(--radius-pill);
  }

  &__dot.is-todo {
    background: var(--color-warning);
  }

  &__dot.is-hidden {
    background: transparent;
  }

  &__main {
    min-width: 0;
  }

  &__title {
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--text-body);
    font-weight: 500;
    line-height: 20px;
    color: var(--text-primary);
    white-space: nowrap;
  }

  &__title.is-read {
    font-weight: 400;
    color: var(--text-secondary);
  }

  &__fold {
    margin-left: 6px;
    font-size: var(--text-label);
    font-weight: 400;
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
  }

  &__preview {
    margin-top: 2px;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--text-label);
    line-height: 18px;
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  &__time {
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  &__read {
    display: inline-flex;
    gap: 4px;
    align-items: center;
    justify-content: center;
    justify-self: end;
    height: 24px;
    padding: 0 var(--space-2);
    font-size: var(--text-label);
    color: var(--text-secondary);
    white-space: nowrap;
    cursor: pointer;
    background: var(--bg-page);
    border: 1px solid var(--border-light);
    border-radius: var(--radius-sm);
    opacity: 0;
    transition: opacity 0.15s ease;
  }

  &:hover &__read,
  &:focus-within &__read {
    opacity: 1;
  }

  &__read:hover {
    color: var(--brand-ink);
    border-color: var(--brand-700);
  }

  &__read:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}
</style>
