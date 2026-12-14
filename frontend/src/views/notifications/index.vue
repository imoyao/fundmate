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
      <button
        v-if="readableCount > 0"
        type="button"
        class="notice-page__action"
        @click="onReadAll"
      >
        全部标为已读
      </button>
    </header>

    <div class="notice-page__segments">
      <SegmentedControl v-model="activeKey" :options="segmentOptions" block />
    </div>

    <p v-if="loading" class="notice-page__state" role="status">消息加载中…</p>
    <div v-else-if="error" class="notice-page__state" role="alert">
      <span>暂时无法加载消息</span>
      <button type="button" class="notice-page__action" @click="fetchList">
        重试
      </button>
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
              <span v-if="item.collapseCount > 1" class="notice-row__fold"
                >+{{ item.collapseCount - 1 }}</span
              >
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
          </button>
        </li>
      </ul>
      <p v-else class="notice-page__state">{{ activeSegment.emptyText }}</p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessageBox } from "element-plus";
import {
  getNotifications,
  markAllNotificationsRead,
  markNotificationRead
} from "@/api/notification";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import CheckIcon from "~icons/ep/check";
import {
  noticeSegments,
  segmentOf,
  toListItem,
  type ListItem,
  type NoticeSegment
} from "@/utils/notificationDisplay";

defineOptions({ name: "Notifications" });

const route = useRoute();
const router = useRouter();

// 单栏列表页，一次取满：家庭级消息在折叠后只有十几条，分页只会让人多滚一次。
const LIST_LIMIT = 200;
const FOCUS_MS = 1200;

const loading = ref(false);
const error = ref(false);
const items = ref<ListItem[]>([]);
const activeKey = ref<NoticeSegment>("fyi");
const counts = ref({ todo: 0, fyi: 0, archive: 0 });
const initialized = ref(false);
const focusId = ref<number | null>(null);

const segmentOptions = computed(() =>
  noticeSegments.map(seg => ({
    label:
      (counts.value[seg.key] ?? 0) > 0
        ? `${seg.name} ${counts.value[seg.key]}`
        : seg.name,
    value: seg.key
  }))
);

const activeSegment = computed(
  () =>
    noticeSegments.find(seg => seg.key === activeKey.value) ?? noticeSegments[1]
);

const visible = computed(() =>
  items.value.filter(item => segmentOf(item) === activeKey.value)
);

const readableCount = computed(() => counts.value.fyi);
const todoCount = computed(() => counts.value.todo);

const fetchList = async () => {
  loading.value = true;
  error.value = false;
  try {
    const res = await getNotifications({ limit: LIST_LIMIT });
    const data = res.data;
    items.value = (data?.items ?? []).map(toListItem);
    counts.value = data?.counts ?? { todo: 0, fyi: 0, archive: 0 };
    // 只在首次进入时给默认分段：之后刷新（如批量已读后重拉）不能把用户从他选的分段拽走。
    if (!initialized.value) {
      if (todoCount.value > 0) activeKey.value = "todo";
      initialized.value = true;
    }
  } catch (e) {
    items.value = [];
    error.value = true;
    console.debug("[notifications] 列表加载失败", e);
  } finally {
    loading.value = false;
  }
};

/** 标已读：不跳转。这是浮层与页面共用的唯一「手动已读」入口。 */
const markRead = async (item: ListItem) => {
  if (item.isRead) return;
  item.isRead = true;
  counts.value = { ...counts.value, fyi: Math.max(0, counts.value.fyi - 1) };
  try {
    await markNotificationRead(item.id);
  } catch (e) {
    item.isRead = false;
    counts.value = { ...counts.value, fyi: counts.value.fyi + 1 };
    console.debug("[notifications] 标记已读失败，已回滚", e);
  }
};

/**
 * 打开一条：提醒点击即已读（读到就算完），待办只跳现场、不自动已读。
 * 两个动作分开写，是因为「别重复打接口」和「能不能去现场」不是同一件事（#3558）。
 */
const onOpen = (item: ListItem) => {
  if (item.kind === "fyi") void markRead(item);
  if (item.actionPath) void router.push(item.actionPath);
};

const onReadAll = async () => {
  const tip = todoCount.value
    ? `清掉当前全部提醒。${todoCount.value} 件事待办不会被动。`
    : "清掉当前全部提醒。";
  try {
    await ElMessageBox.confirm(tip, "全部标为已读", {
      confirmButtonText: "清掉提醒",
      cancelButtonText: "取消",
      type: "warning"
    });
  } catch {
    return; // 用户取消
  }
  try {
    await markAllNotificationsRead();
  } catch (e) {
    console.debug("[notifications] 全部标记已读失败", e);
  }
  await fetchList();
};

/** `?focus=<id>`：从首页或落地页回来时定位到那一条（并自动切到它所在的分段）。 */
const applyFocus = () => {
  const raw = Number(route.query.focus);
  if (!Number.isFinite(raw) || raw <= 0) return;
  const target = items.value.find(item => item.id === raw);
  if (!target) return;
  activeKey.value = segmentOf(target);
  focusId.value = raw;
  void nextTick(() => {
    document
      .getElementById(`notice-row-${raw}`)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
    window.setTimeout(() => {
      focusId.value = null;
    }, FOCUS_MS);
  });
};

watch(
  () => route.query.focus,
  () => applyFocus()
);

onMounted(async () => {
  await fetchList();
  applyFocus();
});
</script>

<style lang="scss" scoped>
.notice-page {
  max-width: 720px;
  padding: var(--space-6) var(--space-standard) var(--space-12);
  margin: 0 auto;

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: var(--space-4);
  }

  &__title {
    font-size: var(--text-title);
    font-weight: 500;
    color: var(--text-primary);
  }

  &__segments {
    margin-bottom: var(--space-3);
  }

  &__action {
    padding: 0;
    font-size: var(--text-label);
    color: var(--brand-ink);
    cursor: pointer;
    background: none;
    border: none;
  }

  &__action:hover {
    opacity: 0.8;
  }

  &__action:focus-visible {
    outline: none;
    border-radius: var(--radius-sm);
    box-shadow: var(--focus-ring);
  }

  &__state {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    justify-content: center;
    padding: var(--space-8) 0;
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
  display: grid;
  grid-template-columns: 8px minmax(0, 1fr) auto 24px;
  gap: var(--space-2);
  align-items: start;
  padding: 10px 8px;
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

  /* 从消息深链进来时高亮 1.2s：用户要知道「刚才说的是哪一条」 */
  &.is-focus {
    background-color: var(--brand-100);
  }

  &__dot {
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
    line-height: 1.5;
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
    display: flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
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
