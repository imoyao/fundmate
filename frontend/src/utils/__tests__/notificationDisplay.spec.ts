import { describe, expect, it } from "vitest";
import type { NotificationItem } from "@/api/notification";
import { segmentOf, toListItem } from "@/utils/notificationDisplay";

function make(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id: 1,
    level: "P1",
    category: "strategy",
    title: "交银优择 C 跌破长期线",
    body: "净值 3.8228 低于 60 日线 4.5282。这是规则按阈值算出的状态变化。",
    source_type: "strategy_signal",
    source_key: "519690:trend_following",
    is_read: false,
    created_at: "2026-12-12T22:52:00",
    read_at: null,
    kind: "fyi",
    action_label: "去策略配置",
    action_path: "/asset/strategies?symbol=519690&strategy=trend_following",
    collapse_count: 3,
    expired: false,
    ...overrides
  };
}

describe("segmentOf", () => {
  it("待办永远在待办段，即使已读", () => {
    expect(segmentOf(toListItem(make({ kind: "todo", is_read: true })))).toBe(
      "todo"
    );
  });

  it("未读提醒在提醒段", () => {
    expect(segmentOf(toListItem(make()))).toBe("fyi");
  });

  it("已读或已过期的提醒进归档", () => {
    expect(segmentOf(toListItem(make({ is_read: true })))).toBe("archive");
    expect(segmentOf(toListItem(make({ expired: true })))).toBe("archive");
  });
});

describe("toListItem", () => {
  it("摘要只取首句——列表不渲染整段正文", () => {
    const item = toListItem(make());
    expect(item.description).toBe("净值 3.8228 低于 60 日线 4.5282。");
    // 第二句（合规声明）绝不能出现在列表摘要里
    expect(item.description).not.toContain("不是买卖建议");
  });

  it("浮层用去掉年份的紧凑时间", () => {
    expect(toListItem(make()).shortTime).toBe("12-12 22:52");
  });

  it("四要素原样透传，前端不自己拼落点", () => {
    const item = toListItem(make());
    expect(item.actionPath).toBe(
      "/asset/strategies?symbol=519690&strategy=trend_following"
    );
    expect(item.actionLabel).toBe("去策略配置");
    expect(item.collapseCount).toBe(3);
  });
});
