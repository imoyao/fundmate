// 对账页的入口参数（#3328）。
//
// 为什么把解析单独成文件、还要有独立用例：这一页的所有请求都靠它（provider /
// 上游账户 / 落点账本），而入口来自 URL —— 用户能改、能收藏、能从旧链接进。
// 解析错一次的后果不是「难看」而是「往错账户上拉数据」或白屏，所以不许猜：
// 缺任何一项就返回 null，由页面给出「回连接页」的兜底。

import type { McpSyncAccount } from "@/api/mcp";

export interface ReconcileEntry {
  provider: string;
  account: McpSyncAccount;
  /** 上游账户显示名（仅用于页面上下文，不参与请求） */
  accountName: string;
  ledgerId: number;
}

type RawQuery = Record<string, unknown>;

function text(value: unknown): string {
  if (typeof value === "string") return value.trim();
  // vue-router 的 query 在重复参数时会给出数组，取第一个即可（不静默丢整条入口）
  if (Array.isArray(value) && typeof value[0] === "string") {
    return value[0].trim();
  }
  return "";
}

/** 解析入口 query；缺参 / 账本 id 非法一律 null */
export function parseReconcileEntry(query: RawQuery): ReconcileEntry | null {
  const provider = text(query.provider);
  const group = text(query.group);
  const id = text(query.account);
  if (!provider || !group || !id) return null;
  const ledgerId = Number(text(query.ledger));
  // 数字 id 用 Number.isFinite 判：`Number("")` 是 0、`Number("abc")` 是 NaN，
  // 只判 `!ledgerId` 会让 "abc" 漏过去（NaN 是 falsy 但会一路传进请求 URL）
  if (!Number.isFinite(ledgerId) || ledgerId <= 0) return null;
  return {
    provider,
    account: { group, id },
    accountName: text(query.name),
    ledgerId
  };
}

/** 反向：把入口拼回 query。
 *
 * 「去导入流水」要把同一组参数带过去，否则用户在新页面又要重选一遍账户与账本 ——
 * 那正是本卡要消灭的负担。
 */
export function entryToQuery(entry: ReconcileEntry): Record<string, string> {
  const query: Record<string, string> = {
    provider: entry.provider,
    group: entry.account.group,
    account: entry.account.id,
    ledger: String(entry.ledgerId)
  };
  if (entry.accountName) query.name = entry.accountName;
  return query;
}
