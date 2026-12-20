<!--
  消息中心 · /notifications（docs/design/notifications-ia.md §7.3 / §13）

  统一 shell 的「消息」页签：单栏列表页，**没有右侧详情面板**——一条消息的详情
  就是它自己的落地页（策略配置 / 对账中心 / 自选），再排一次版只是多一层。
  它存在的理由：浮层只放得下 6 条、归档要有地方查、落地页返回要有稳定 URL。
-->
<template>
  <div class="notice-page">
    <NotificationHubShell
      subtitle="待办、提醒与归档都在这里；点一条直接去它的现场。"
    >
      <template #action>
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
      </template>

      <div class="notice-page__body">
        <NotificationSignalBlock class="notice-page__signals" />

        <div class="notice-page__segments">
          <SegmentedControl
            v-model="activeKey"
            :options="segmentOptions"
            block
          />
        </div>

        <NoticeArchiveBar
          v-if="activeKey === 'archive' && archiveCount > 0"
          :count="archiveCount"
          :loading="clearingArchive"
          @clear="onClearArchive"
        />

        <p v-if="loading" class="notice-page__state" role="status">
          消息加载中…
        </p>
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
              @keydown.enter.self.prevent="onOpen(item)"
            >
              <span
                class="notice-row__dot"
                :class="[`is-${item.kind}`, { 'is-hidden': item.isRead }]"
                aria-hidden="true"
              />
              <div class="notice-row__main">
                <div class="notice-row__head">
                  <p
                    class="notice-row__title"
                    :class="{ 'is-read': item.isRead }"
                  >
                    {{ item.title }}
                  </p>
                  <span v-if="item.collapseCount > 1" class="notice-row__fold">
                    已折叠 {{ item.collapseCount }} 次
                  </span>
                </div>
                <p v-if="item.description" class="notice-row__preview">
                  {{ item.description }}
                </p>
              </div>
              <div class="notice-row__side">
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
                <button
                  v-if="item.kind === 'fyi'"
                  type="button"
                  class="notice-row__read notice-row__del"
                  title="删除消息"
                  aria-label="删除消息"
                  @click.stop="startDelete(item)"
                >
                  <IconifyIconOffline :icon="DeleteIcon" />
                  <span>删除</span>
                </button>
              </div>
              <NoticeDeleteConfirm
                v-if="pendingDeleteId === item.id"
                v-model:checked="deleteRuleChecked"
                :item="item"
                :busy="deletingId === item.id"
                @cancel="cancelDelete"
                @confirm="onConfirmDelete(item)"
              />
            </li>
          </ul>
          <p v-else class="notice-page__state">
            {{ activeSegment.emptyText }}
          </p>
        </template>
      </div>
    </NotificationHubShell>
  </div>
</template>

<script setup lang="ts">
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import NotificationHubShell from "@/components/NotificationHubShell/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import CheckIcon from "~icons/ep/check";
import DeleteIcon from "~icons/ep/delete";
import { useNotificationCenter } from "./composables/useNotificationCenter";
import NotificationSignalBlock from "./components/NotificationSignalBlock.vue";
import NoticeArchiveBar from "./components/NoticeArchiveBar.vue";
import NoticeDeleteConfirm from "./components/NoticeDeleteConfirm.vue";

defineOptions({ name: "Notifications" });

const {
  loading,
  error,
  activeKey,
  focusId,
  segmentOptions,
  activeSegment,
  visible,
  readableCount,
  archiveCount,
  readAllLabel,
  pendingDeleteId,
  deleteRuleChecked,
  deletingId,
  clearingArchive,
  fetchList,
  markRead,
  onOpen,
  onReadAll,
  startDelete,
  cancelDelete,
  onConfirmDelete,
  onClearArchive
} = useNotificationCenter();
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.notice-page {
  max-width: 720px;
  min-height: 100%;
  padding-top: var(--space-5);
  margin: 0 auto;

  /* 与 PageHeaderBar 的窄屏内边距（--space-compact）对齐，避免窄屏左缘错开 */
  @include bp.below("md") {
    &__body {
      padding-right: var(--space-compact);
      padding-left: var(--space-compact);
    }
  }

  &__body {
    padding: var(--space-4) var(--space-standard) var(--space-12);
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
  grid-template-columns: 8px minmax(0, 1fr) auto;
  gap: var(--space-3);
  align-items: start;
  min-height: 88px;
  padding: var(--space-compact);
  cursor: pointer;
  border-bottom: 1px solid var(--border-light);
  transition: background-color 0.15s ease;

  /* 触屏没有 hover：按钮常驻可见，否则「标为已读」永远点不到 */
  @media (hover: none) {
    &__read {
      opacity: 1;
    }
  }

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
    margin-top: 9px;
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

  &__head {
    display: flex;
    gap: var(--space-2);
    align-items: baseline;
  }

  &__title {
    flex: 1;
    min-width: 0;
    margin: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--text-body);
    font-weight: 500;
    line-height: 1.5;
    color: var(--text-primary);
    white-space: nowrap;
  }

  &__title.is-read {
    font-weight: 400;
    color: var(--text-secondary);
  }

  &__fold {
    flex: none;
    font-size: var(--text-label);
    font-weight: 400;
    font-variant-numeric: tabular-nums;
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  &__preview {
    display: -webkit-box;
    margin: var(--space-1) 0 0;
    overflow: hidden;
    -webkit-line-clamp: 2;
    font-size: var(--text-small);
    line-height: 1.45;
    color: var(--text-tertiary-ink);
    -webkit-box-orient: vertical;
  }

  &__side {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    align-items: flex-end;
  }

  &__time {
    font-size: var(--text-label);
    font-variant-numeric: tabular-nums;
    line-height: 1.5;
    color: var(--text-tertiary-ink);
    white-space: nowrap;
  }

  &__read {
    display: inline-flex;
    gap: 4px;
    align-items: center;
    justify-content: center;
    height: 32px;
    padding: 0 var(--space-3);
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

  &__read:hover,
  &__del:hover {
    color: var(--brand-ink);
    border-color: var(--brand-700);
  }

  &__del:hover {
    color: var(--color-danger-ink);
    border-color: var(--color-danger);
  }

  &__del {
    opacity: 1;
  }

  &__read:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
}
</style>
