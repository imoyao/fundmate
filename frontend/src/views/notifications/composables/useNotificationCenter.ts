import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  clearNotificationsArchive,
  deleteNotification,
  getNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  stopNotificationRule
} from "@/api/notification";
import {
  noticeSegments,
  segmentOf,
  toListItem,
  type ListItem,
  type NoticeSegment
} from "@/utils/notificationDisplay";

// 单栏列表页：一次取满**折叠后**的全部分组（后端扫描窗口上限 500），
// 让三段数字与列表条目来自同一个折叠结果——此前按 200 原始行截断再折叠，
// 同标的原始消息一多就会「归档 75 只看到 2 条」。
const LIST_LIMIT = 500;
const FOCUS_MS = 1200;

/**
 * 消息中心的状态与动作。
 *
 * 逻辑不留在 `.vue` 里，一是页面规模门禁（400 行），二是这套「拉列表 → 分段 →
 * 标已读 → 定位」在浮层与页面里是同一套语义（docs/design/notifications-ia.md §7.3）。
 */
export function useNotificationCenter() {
  const route = useRoute();
  const router = useRouter();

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
      noticeSegments.find(seg => seg.key === activeKey.value) ??
      noticeSegments[1]
  );

  const visible = computed(() =>
    items.value.filter(item => segmentOf(item) === activeKey.value)
  );

  const readableCount = computed(() => counts.value.fyi);
  const todoCount = computed(() => counts.value.todo);
  const archiveCount = computed(() => counts.value.archive);
  /** 批量按钮文案：只数能清掉的提醒，待办不参与（notifications-ia.md §8） */
  const readAllLabel = computed(() => `全部已读 ${readableCount.value}`);

  // 行内删除确认条：一次只展开一行；勾选默认不勾（删消息不默认删规则）。
  const pendingDeleteId = ref<number | null>(null);
  const deleteRuleChecked = ref(false);
  const deletingId = ref<number | null>(null);
  const clearingArchive = ref(false);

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
    // 待办不进批量已读：它的终态是「处理完」，不是「读过」。
    // 所以文案必须把两件事分开写，m=0 时省略后半句。
    const tip = todoCount.value
      ? `清掉 ${readableCount.value} 条提醒。${todoCount.value} 件事待办不会被动。`
      : `清掉 ${readableCount.value} 条提醒。`;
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
      ElMessage.success("已标为已读");
    } catch (e) {
      // 失败不弹成功回执：回执只在真的写成功之后
      console.debug("[notifications] 全部标记已读失败", e);
    }
    await fetchList();
  };

  /** 打开行内删除确认条（不弹窗）；勾选框每次重置为未勾选。 */
  const startDelete = (item: ListItem) => {
    if (item.kind === "todo") return;
    pendingDeleteId.value = item.id;
    deleteRuleChecked.value = false;
  };

  const cancelDelete = () => {
    pendingDeleteId.value = null;
    deleteRuleChecked.value = false;
  };

  const ruleCanStop = (item: ListItem) => Boolean(item.context?.rule?.can_stop);

  /** 确认按钮文案：勾选关闭规则后随动作变化，持仓时先给「仍要关闭并删除」。 */
  const deletePrimaryLabel = (item: ListItem) => {
    if (!deleteRuleChecked.value || !ruleCanStop(item)) return "删除消息";
    return item.context?.is_held ? "仍要关闭并删除" : "删除并关闭提醒";
  };

  /** 删除消息 +（可选）关闭来源提醒规则。两者是独立请求，规则只有勾选才会动。 */
  const onConfirmDelete = async (item: ListItem) => {
    if (deletingId.value !== null) return;
    deletingId.value = item.id;
    const shouldStop = deleteRuleChecked.value && ruleCanStop(item);
    try {
      if (shouldStop) {
        try {
          await stopNotificationRule(item.id);
        } catch (e) {
          console.debug("[notifications] 关闭提醒失败，未删除消息", e);
          ElMessage.error("关闭提醒失败，消息未删除");
          await fetchList();
          return;
        }
      }
      try {
        await deleteNotification(item.id);
      } catch (e) {
        console.debug("[notifications] 删除消息失败", e);
        ElMessage.error("删除消息失败");
        await fetchList();
        return;
      }
      const seg = segmentOf(item);
      items.value = items.value.filter(row => row.id !== item.id);
      counts.value = {
        ...counts.value,
        [seg]: Math.max(0, (counts.value[seg] ?? 0) - 1)
      };
      cancelDelete();
      ElMessage.success(shouldStop ? "已删除消息并关闭提醒" : "已删除消息");
    } finally {
      deletingId.value = null;
    }
  };

  /** 清空归档：只清已读 / 过期提醒，待办与未读提醒不动（二次确认）。 */
  const onClearArchive = async () => {
    const total = archiveCount.value;
    if (total <= 0 || clearingArchive.value) return;
    try {
      await ElMessageBox.confirm(
        `清空 ${total} 条已读 / 过期提醒？待办与未读提醒不会被动。`,
        "清空归档",
        {
          confirmButtonText: "清空归档",
          cancelButtonText: "取消",
          type: "warning"
        }
      );
    } catch {
      return;
    }
    clearingArchive.value = true;
    try {
      await clearNotificationsArchive();
      ElMessage.success("已清空归档");
    } catch (e) {
      console.debug("[notifications] 清空归档失败", e);
      ElMessage.error("清空归档失败");
    } finally {
      clearingArchive.value = false;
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

  return {
    loading,
    error,
    activeKey,
    focusId,
    segmentOptions,
    activeSegment,
    visible,
    readableCount,
    todoCount,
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
    ruleCanStop,
    deletePrimaryLabel,
    onConfirmDelete,
    onClearArchive
  };
}
