// 消息的展示模型与分段定义（lay-notice 浮层与 /notifications 页共用）。
//
// WHY 放 utils 而不是 layout 里：浮层（layout）与消息中心页（views）都要用同一套
// 展示模型，放在任一侧都会让另一侧跨层引用。这里只做纯数据变换，不碰 DOM 与请求。
//
// 落点不在这里算：`action_path` 由后端按 `message_specs` 注册表派生并下发
// （设计文档 docs/design/notifications-ia.md §3.2）。前端不认识任何业务类别，
// 因此原来的 `deeplink.ts`（按 category 猜路径）已删除。
import { formatDateTime } from "@/utils/date";
import type { NotificationContext, NotificationItem } from "@/api/notification";

/** 消息列表项 */
export interface ListItem {
  /** 通知主键：列表渲染 key，也是「标记已读」的入参 */
  id: number;
  title: string;
  /** 正文首句，**单行显示**；全文只在详情/落地页出现 */
  description: string;
  /** 已格式化的时间文案（YYYY-MM-DD HH:mm） */
  datetime: string;
  /** 列表右侧的紧凑时间（MM-DD HH:mm）：浮层只有 380px，完整年份会挤掉标题 */
  shortTime: string;
  isRead: boolean;
  /** 待办（需动手）/ 提醒（读到即完）。决定能否被「全部已读」清掉 */
  kind: "todo" | "fyi";
  actionLabel: string;
  actionPath: string | null;
  /** 本条代表了几条（同业务键已折叠） */
  collapseCount: number;
  expired: boolean;
  /** 自选提醒的规则 / 自选 / 持仓上下文；普通消息为 null */
  context: NotificationContext | null;
}

/** 分段：按「要不要我动手」分，不按数据来源分（来源 Tab 是旧方案，已废） */
export type NoticeSegment = "todo" | "fyi" | "archive";

export interface SegmentItem {
  key: NoticeSegment;
  name: string;
  emptyText: string;
}

export const noticeSegments: SegmentItem[] = [
  { key: "todo", name: "待办", emptyText: "暂无待办" },
  { key: "fyi", name: "提醒", emptyText: "暂无提醒" },
  { key: "archive", name: "归档", emptyText: "暂无归档" }
];

/**
 * 一条消息落在哪一段。
 *
 * 待办永远在待办段（它没有「已读」这个终态）；提醒读过了、或过了 ttl，就进归档。
 * 归档不删：它是查账入口，删掉等于「消息消失了」。
 */
export function segmentOf(item: ListItem): NoticeSegment {
  if (item.kind === "todo") return "todo";
  if (item.isRead || item.expired) return "archive";
  return "fyi";
}

/**
 * 正文 → 单行摘要。
 *
 * 不按固定字数截断：`line-clamp: 1` 已经处理溢出，这里只把换行压平，
 * 否则多行正文会在单行容器里露出半行。取到第一个句号为止，保证是「一句话」。
 */
function toPreview(body: string | null): string {
  const text = (body ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "";
  const stop = text.search(/[。！？]/);
  return stop > 0 ? text.slice(0, stop + 1) : text;
}

/** 后端单条通知 → 展示模型 */
export function toListItem(item: NotificationItem): ListItem {
  const datetime = formatDateTime(item.created_at ?? "");
  return {
    id: item.id,
    title: item.title,
    description: toPreview(item.body),
    datetime,
    shortTime: datetime.slice(5),
    isRead: item.is_read,
    kind: item.kind === "todo" ? "todo" : "fyi",
    actionLabel: item.action_label ?? "",
    actionPath: item.action_path ?? null,
    collapseCount: item.collapse_count ?? 1,
    expired: Boolean(item.expired),
    context: item.context ?? null
  };
}
