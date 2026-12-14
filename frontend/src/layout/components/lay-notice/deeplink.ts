// 站内消息 → 落地页的跳转目标。
//
// WHY 从 index.vue 里抽出来（2026-12-11，#3557）
//     原先 `deeplinkTarget()` 写在组件的 `<script setup>` 里，只能靠 e2e 覆盖，
//     单测点不到。而它恰恰是「点消息能不能到现场」的唯一判据：拼错一个 query 名、
//     漏掉一个 category，界面上表现为「点了没反应」，没有任何报错。
//     抽成纯函数后，四类目标（含新增的策略类）可以逐个钉死。
//
// 跳转口径的取舍：**只有确定的目标才返回路径**，其余返回 null。
//     返回一个「看起来像落地页」的兜底路由，会让用户以为功能坏了——比不给跳更糟。
import type { NotificationCategory } from "@/api/notification";

export interface DeeplinkSource {
  category: NotificationCategory;
  /** 来源业务键：调仓=逗号分隔的组合 code；策略=`symbol:strategy_code` */
  sourceKey: string | null;
}

/** 调仓类：单组合直达组合详情，多组合无法二选一，退到自选页 */
function rebalanceTarget(sourceKey: string | null): string | null {
  const codes = (sourceKey ?? "")
    .split(",")
    .map(s => s.trim())
    .filter(Boolean);
  if (codes.length === 1) return `/portfolio/${encodeURIComponent(codes[0])}`;
  if (codes.length === 0) return null;
  return "/watchlist";
}

/**
 * 策略类：`/asset/strategies?symbol=<标的>&strategy=<策略 code>`。
 *
 * 用 `lastIndexOf(':')` 而不是 `split(':')`：策略 code 里一旦出现冒号（现在没有，
 * 但 `source_key` 是自由拼接的字符串列），`split` 会把 code 截成半截，
 * 而页面会拿着半截 code 去筛——筛出空列表，且没有任何报错。
 */
function strategyTarget(sourceKey: string | null): string | null {
  const raw = (sourceKey ?? "").trim();
  const sep = raw.lastIndexOf(":");
  if (sep <= 0) return null;
  const symbol = raw.slice(0, sep).trim();
  const code = raw.slice(sep + 1).trim();
  if (!symbol || !code) return null;
  return `/asset/strategies?symbol=${encodeURIComponent(symbol)}&strategy=${encodeURIComponent(code)}`;
}

/**
 * 点击一条消息应该去哪（`null` = 该类别没有落地页，只标已读）。
 *
 * 新增类别时**必须**在这里给出目标或明确返回 null：默认分支不能是「猜一个页面」。
 */
export function deeplinkTarget(item: DeeplinkSource): string | null {
  if (item.category === "report") return "/analysis";
  if (item.category === "strategy") return strategyTarget(item.sourceKey);
  if (item.category !== "rebalance") return null;
  return rebalanceTarget(item.sourceKey);
}
