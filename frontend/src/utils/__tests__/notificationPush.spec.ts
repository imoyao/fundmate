/**
 * 站内提醒（应用内弹窗）的纯判据回归。
 *
 * 钉的是「弹哪条、不弹哪条」四条口径（改实现前先看 `utils/notificationPush.ts` 头注释）：
 * 1. 已读 / 已过期 / 已弹过 一律不弹；
 * 2. 静音类别不弹（消息仍进消息盒，只是不弹窗）；
 * 3. 顺序与首页横栏同口径（级别高者先、同级新者先），并截到上限；
 * 4. 偏好归一化：脏值丢弃、缺字段回默认——不让旧数据把整份偏好判死。
 */
import { describe, expect, it } from "vitest";
import type { NotificationItem } from "@/api/notification";
import {
  DEFAULT_PUSH_PREFS,
  MAX_PUSH_PER_POLL,
  PUSH_INTERVAL_OPTIONS,
  mergeSeenIds,
  normalizePushPrefs,
  pickPushable,
  pushBody
} from "@/utils/notificationPush";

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
    collapse_count: 1,
    expired: false,
    ...overrides
  };
}

describe("pickPushable：该弹哪几条", () => {
  const noMute = { mutedCategories: [] };

  it("已读 / 已过期 / 已弹过 都不弹", () => {
    const items = [
      make({ id: 1, is_read: true }),
      make({ id: 2, expired: true }),
      make({ id: 3 })
    ];
    const picked = pickPushable(items, new Set([3]), noMute);
    expect(picked).toEqual([]);
  });

  it("静音类别不弹——即使未读未过期", () => {
    const items = [
      make({ id: 1, category: "watchlist" }),
      make({ id: 2, category: "strategy" })
    ];
    const picked = pickPushable(items, new Set(), {
      mutedCategories: ["watchlist"]
    });
    expect(picked.map(i => i.id)).toEqual([2]);
  });

  it("顺序：级别高者先，同级新者（id 大）先；并截到上限", () => {
    const items = [
      make({ id: 10, level: "P2" }),
      make({ id: 11, level: "P0" }),
      make({ id: 12, level: "P1" }),
      make({ id: 13, level: "P1" })
    ];
    const picked = pickPushable(items, new Set(), noMute);
    expect(picked.map(i => i.id)).toEqual(
      [11, 13, 12, 10].slice(0, MAX_PUSH_PER_POLL)
    );
    expect(pickPushable(items, new Set(), noMute, 2).map(i => i.id)).toEqual([
      11, 13
    ]);
  });
});

describe("normalizePushPrefs：脏值不让整份偏好失效", () => {
  it("非对象 → null（该侧按无值处理）", () => {
    expect(normalizePushPrefs(null)).toBeNull();
    expect(normalizePushPrefs("x")).toBeNull();
    expect(normalizePushPrefs([])).toBeNull();
  });

  it("缺字段回默认，非法类别 / 非法档位被丢弃", () => {
    const got = normalizePushPrefs({
      mutedCategories: ["watchlist", "not_a_category", 42],
      intervalSec: 7
    });
    expect(got).toEqual({
      enabled: DEFAULT_PUSH_PREFS.enabled,
      mutedCategories: ["watchlist"],
      intervalSec: DEFAULT_PUSH_PREFS.intervalSec
    });
  });

  it("合法档位与合法类别原样保留，重复类别去重", () => {
    const interval = PUSH_INTERVAL_OPTIONS[2].value;
    expect(
      normalizePushPrefs({
        enabled: false,
        mutedCategories: ["strategy", "strategy", "report"],
        intervalSec: interval
      })
    ).toEqual({
      enabled: false,
      mutedCategories: ["strategy", "report"],
      intervalSec: interval
    });
  });
});

describe("弹窗正文与已弹集合", () => {
  it("正文取消息盒同一套摘要（首句，不含合规尾句）", () => {
    const body = pushBody(make());
    expect(body).toBe("净值 3.8228 低于 60 日线 4.5282。");
    expect(body).not.toContain("不是买卖建议");
  });

  it("mergeSeenIds 取并集并按上限保留较新的（id 大的）", () => {
    expect(mergeSeenIds([1, 2], [2, 3])).toEqual([1, 2, 3]);
    expect(mergeSeenIds([1, 2, 3], [4], 2)).toEqual([3, 4]);
  });
});
