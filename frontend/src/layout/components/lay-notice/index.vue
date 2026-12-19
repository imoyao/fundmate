<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessageBox } from "element-plus";
import {
  getNotifications,
  getUnreadCount,
  markAllNotificationsRead,
  markNotificationRead
} from "@/api/notification";
import SegmentedControl from "@/components/SegmentedControl/index.vue";
import {
  noticeSegments,
  segmentOf,
  toListItem,
  type ListItem,
  type NoticeSegment
} from "@/utils/notificationDisplay";
import NoticeList from "./components/NoticeList.vue";
import BellIcon from "~icons/ep/bell";

defineOptions({ name: "LayNotice" });

const router = useRouter();
const dropdownRef = ref();

// 单次最多要 50 条：铃铛是下拉，超过这个量也不会有人翻，再多只拖慢首开。
const LIST_LIMIT = 50;
// 一个分段在浮层里最多露 6 条：露满就是一块滚动区，用户不如直接进「查看全部」。
const SEGMENT_PREVIEW = 6;

const loading = ref(false);
const error = ref(false);
const items = ref<ListItem[]>([]);
const activeKey = ref<NoticeSegment>("fyi");
const firstLoad = ref(true);
const unreadCount = ref(0);
/** 三段计数全部来自后端，与红点、列表同源（见 data.ts 的分段说明） */
const counts = ref({ todo: 0, fyi: 0, archive: 0 });

/** 分段标签上的数字来自后端 `counts`，不在本地 filter——本地算的是「当前这一页」，
 *  和红点对不上时用户会以为消息丢了。0 不显示，避免「归档 0」这种噪音。 */
const segmentOptions = computed(() =>
  noticeSegments.map(seg => ({
    label:
      (counts.value?.[seg.key] ?? 0) > 0
        ? `${seg.name} ${counts.value?.[seg.key]}`
        : seg.name,
    value: seg.key
  }))
);

const activeSegment = computed(
  () =>
    noticeSegments.find(seg => seg.key === activeKey.value) ?? noticeSegments[1]
);

const visible = computed(() =>
  items.value
    .filter(item => segmentOf(item) === activeKey.value)
    .slice(0, SEGMENT_PREVIEW)
);

const readableCount = computed(() => counts.value?.fyi ?? 0);
const todoCount = computed(() => counts.value?.todo ?? 0);

const fetchList = async () => {
  loading.value = true;
  error.value = false;
  try {
    const res = await getNotifications({ limit: LIST_LIMIT });
    const data = res.data;
    items.value = (data?.items ?? []).map(toListItem);
    unreadCount.value = data?.unread_count ?? 0;
    counts.value = data?.counts ?? { todo: 0, fyi: 0, archive: 0 };
    // 首次展开：有待办先看待办（那是有事要做的），否则看提醒
    if (firstLoad.value) {
      activeKey.value = todoCount.value > 0 ? "todo" : "fyi";
      firstLoad.value = false;
    }
  } catch (e) {
    // 失败态不落到「0 条」：整块换成错误提示（模板 role="alert" 分支），
    // 与首页「资产加载失败不显示 ¥0」同一原则。
    items.value = [];
    error.value = true;
    console.debug("[lay-notice] 通知列表加载失败", e);
  } finally {
    loading.value = false;
  }
};

/** 未读数用独立轻量端点，不开铃铛也要把红点点上 */
const fetchUnreadCount = async () => {
  try {
    const res = await getUnreadCount();
    unreadCount.value = res.data?.unread_count ?? 0;
  } catch (e) {
    console.debug("[lay-notice] 未读数拉取失败，沿用上次值", e);
  }
};

const onVisibleChange = (visiblePanel: boolean) => {
  // 每次展开都重拉：本地没有失效机制，缓存住会让「本次会话新增的消息」始终不出现，
  // 而红点（走另一个端点）已经涨了。
  if (visiblePanel) void fetchList();
};

const close = () => dropdownRef.value?.handleClose?.();

/** 标已读：乐观更新 + 失败回滚。不跳转——「读过」与「去现场」是两个动作。 */
const markRead = async (item: ListItem) => {
  if (item.isRead) return;
  item.isRead = true;
  unreadCount.value = Math.max(0, unreadCount.value - 1);
  counts.value = { ...counts.value, fyi: Math.max(0, counts.value.fyi - 1) };
  try {
    await markNotificationRead(item.id);
  } catch (e) {
    item.isRead = false;
    unreadCount.value += 1;
    counts.value = { ...counts.value, fyi: counts.value.fyi + 1 };
    console.debug("[lay-notice] 标记已读失败，已回滚", e);
  }
};

/**
 * 打开一条。已读规则按 kind 分（设计文档 §4）：
 * - 提醒：读到就算完，点击即已读；
 * - 待办：点开只是去了现场，事情还没做完，**不**自动已读（否则缺口从界面上消失而事情仍在）。
 */
const onOpen = (item: ListItem) => {
  close();
  if (item.kind === "fyi") void markRead(item);
  if (item.actionPath) void router.push(item.actionPath);
};

const onRead = (item: ListItem) => {
  void markRead(item);
};

/** 全部已读：只清提醒，待办不动。确认文案把两件事分开写，避免用户以为缺口被清掉了。 */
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
  const snapshot = items.value.map(row => row.isRead);
  items.value.forEach(row => {
    if (row.kind === "fyi") row.isRead = true;
  });
  unreadCount.value = todoCount.value;
  counts.value = {
    ...counts.value,
    fyi: 0,
    archive: (counts.value?.archive ?? 0) + readableCount.value
  };
  try {
    await markAllNotificationsRead();
  } catch (e) {
    items.value.forEach((row, index) => {
      row.isRead = snapshot[index];
    });
    await fetchUnreadCount();
    await fetchList();
    console.debug("[lay-notice] 全部标记已读失败，已回滚", e);
  }
};

const goAll = () => {
  close();
  void router.push("/notifications");
};

const goSettings = () => {
  close();
  void router.push("/settings/notifications");
};

/** 提醒中心（源 CNB #1684 二轮）：铃铛浮层底部直达，免得用户找入口 */
const goAlertCenter = () => {
  close();
  void router.push("/asset/alert-center");
};

onMounted(() => {
  void fetchUnreadCount();
});
</script>

<template>
  <el-dropdown
    ref="dropdownRef"
    trigger="click"
    placement="bottom-end"
    @visible-change="onVisibleChange"
  >
    <span
      :class="[
        'dropdown-badge',
        'navbar-bg-hover',
        'select-none',
        Number(unreadCount) !== 0 && 'mr-[10px]'
      ]"
    >
      <el-badge :value="Number(unreadCount) === 0 ? '' : unreadCount" :max="99">
        <span class="dropdown-badge__icon">
          <IconifyIconOffline :icon="BellIcon" />
        </span>
      </el-badge>
    </span>
    <template #dropdown>
      <el-dropdown-menu>
        <div class="notice-panel">
          <div class="notice-panel__head">
            <span class="notice-panel__title">消息</span>
          </div>

          <!-- 三态：加载 / 失败 / 数据。失败态不显示 0 条，只说取不到。 -->
          <p v-if="loading" class="notice-panel__state" role="status">
            消息加载中…
          </p>
          <div v-else-if="error" class="notice-panel__state" role="alert">
            <span>暂时无法加载消息</span>
            <button type="button" class="notice-panel__link" @click="fetchList">
              重试
            </button>
          </div>
          <template v-else>
            <div class="notice-panel__segments">
              <SegmentedControl
                v-model="activeKey"
                :options="segmentOptions"
                size="small"
                block
              />
            </div>
            <el-scrollbar max-height="320px">
              <div class="notice-panel__list">
                <NoticeList
                  :list="visible"
                  :empty-text="activeSegment.emptyText"
                  @open="onOpen"
                  @read="onRead"
                />
              </div>
            </el-scrollbar>
            <!-- 底部工具行：列表翻到底是决策点（与 Gmail 底部批量条同理）。
                 放标题右侧时它会被当成 Tab 的一部分，这也是旧版「全部已读」没人看见的原因。 -->
            <div class="notice-panel__foot">
              <button
                v-if="readableCount > 0"
                type="button"
                class="notice-panel__link"
                @click="onReadAll"
              >
                全部已读 {{ readableCount }}
              </button>
              <span v-else />
              <span class="notice-panel__foot-right">
                <button
                  type="button"
                  class="notice-panel__link"
                  @click="goAlertCenter"
                >
                  提醒中心
                </button>
                <button
                  type="button"
                  class="notice-panel__link"
                  @click="goSettings"
                >
                  消息设置
                </button>
                <button type="button" class="notice-panel__link" @click="goAll">
                  查看全部 ›
                </button>
              </span>
            </div>
          </template>
        </div>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.dropdown-badge {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 48px;
  cursor: pointer;

  &__icon {
    font-size: var(--text-num-strong);
  }
}

.notice-panel {
  width: 380px;

  /* 窄屏留出左右余量。位置必须压在 `width` 之后、嵌套规则之前：
     媒体查询不改变特异性，靠「后写的胜出」覆盖上面的 380px。 */
  @include bp.below("sm") {
    width: 320px;
  }

  &__head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--space-3) var(--space-standard) 0;
  }

  &__title {
    font-size: var(--text-small);
    font-weight: 500;
    color: var(--text-primary);
  }

  &__segments {
    padding: var(--space-3) var(--space-standard) 0;
  }

  &__list {
    padding: 0 var(--space-standard);
  }

  &__foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--space-2) var(--space-standard);
    border-top: 1px solid var(--border-light);
  }

  &__foot-right {
    display: inline-flex;
    gap: var(--space-3);
    align-items: center;
  }

  &__link {
    padding: 0;
    font-size: var(--text-label);
    color: var(--brand-ink);
    cursor: pointer;
    background: none;
    border: none;
  }

  &__link:hover {
    opacity: 0.8;
  }

  &__link:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }

  &__state {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    justify-content: center;
    padding: var(--space-6) var(--space-standard);
    font-size: var(--text-label);
    color: var(--text-secondary);
  }
}
</style>
