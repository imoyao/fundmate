// 账本页「数据同步」区块的展示模型（D140）。
//
// 为什么把这几行抽出来单独测：卡片组件里全是模板，唯一会算错的地方就是
// 「缺字段怎么显示」和「时间怎么落地」。这两处错都不报错、只是显示成
// 0 元或差 8 小时的日期 —— 用户会当成账本数据本身错了。

import type { McpSyncCapability, McpUpstreamStatement } from "@/api/mcp";

export interface SyncMetric {
  key: string;
  label: string;
  /** null = 上游没给这个字段，展示成占位符而不是 0 */
  value: number | null;
  /** 差额类指标带正负号；余额类不带（-0.00 会被读成「欠钱」） */
  signed?: boolean;
}

/** 上游声明 → 指标格（顺序即展示顺序：上游三项、负债、本地对照、差额） */
export function buildSyncMetrics(
  statement: McpUpstreamStatement | null
): SyncMetric[] {
  if (!statement) return [];
  return [
    { key: "total-asset", label: "上游总资产", value: statement.total_asset },
    {
      key: "available-funds",
      label: "可用资金",
      value: statement.available_funds
    },
    {
      key: "upstream-market",
      label: "上游持仓市值",
      value: statement.total_market_value
    },
    { key: "liability", label: "总负债", value: statement.total_liability },
    {
      key: "local-market",
      label: "本地持仓市值",
      value: statement.local_market_value
    },
    {
      key: "diff",
      label: "差额（上游 − 本地）",
      value: statement.diff_market_value,
      signed: true
    }
  ];
}

/** 能力矩阵拆成「已接通 / 待接入」，前端分别用对勾与灰字呈现 */
export function splitCapabilities(caps: McpSyncCapability[]): {
  ready: McpSyncCapability[];
  planned: McpSyncCapability[];
} {
  return {
    ready: caps.filter(item => item.status === "ready"),
    planned: caps.filter(item => item.status === "planned")
  };
}

/**
 * 后端时间 → 「YYYY-MM-DD HH:mm」。
 *
 * 后端存的是**东八区朴素墙钟**（如 `2026-11-30T18:20:03`，没有时区后缀）。
 * 直接 `new Date(iso)` 会按浏览器所在时区重新解释：用户在 UTC+0 打开会看到
 * 比实际早 8 小时的「上次同步」。这里只做字符串截取，不做时区换算。
 */
export function formatSyncMoment(iso: string | null): string {
  if (!iso) return "";
  const matched = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(iso);
  return matched ? `${matched[1]} ${matched[2]}` : iso;
}

/** 金额千分位（确定性实现：不依赖运行环境的 Intl 数据） */
export function formatAmount(value: number): string {
  const [intPart, decPart] = Math.abs(value).toFixed(2).split(".");
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${grouped}.${decPart}`;
}

/** 「较上次同步 增加/减少 ¥x」；没有上一条声明时返回空串（不编造变化） */
export function changeTextOf(
  change: { previous_as_of: string | null; total_asset: number } | null
): string {
  if (!change || change.total_asset === 0) return "";
  const word = change.total_asset > 0 ? "增加" : "减少";
  return `较上次同步${word} ¥${formatAmount(change.total_asset)}`;
}
