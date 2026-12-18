/**
 * 能力目录的**纯逻辑**（#3743）：派生问句、触发词匹配、图标映射。
 *
 * 为什么独立成文件：这些规则要被三处复用（空态目录 / 抽屉 / 对话中浮现），
 * 且与 Vue 无关，拆出来才能用 vitest 直接钉住。后端清单（GET
 * /api/agent/capabilities/）是单一真源，本模块只做「展示与交互派生」，
 * **不新增任何能力名 / 问句硬编码**——新增能力只要进后端清单就自动可见。
 */
import type { AgentCapability } from "@/api/agent";

/** 分组展示顺序（后端 group_labels 给名字，顺序在这里定；未知组排最后）。 */
export const GROUP_ORDER = ["account", "fund", "macro", "analysis", "external"];

/** 图标键 → element-plus 图标名。缺省按分组给通用图标，不为每个工具配图标（会失真）。 */
const GROUP_ICON: Record<string, string> = {
  account: "Wallet",
  fund: "Coin",
  macro: "Sunny",
  analysis: "DataAnalysis",
  external: "Connection"
};

/** 取能力的展示图标键：优先后端 icon_key，缺省按分组。 */
export function iconOf(cap: AgentCapability): string {
  return cap.icon_key || GROUP_ICON[cap.group] || "Grid";
}

/**
 * 派生「问一句」——点能力卡片后真正发出去的问题。
 *
 * 关键纪律：**参数在进入对话前就补齐**，绝不让 Agent 反问「查哪只基金」。
 * - inline 且给了 symbol：把标的编进问句（如「查 110011 的档案」）；
 * - inline 但没给 symbol：返回空串，调用方必须先就地填参（不能发出去）；
 * - analysis（Skill）：「用<label>框架帮我分析我的持仓」，作用于对话中已有数据；
 * - 其余零参数：「我的<label>怎么样？」。
 */
export function deriveAsk(cap: AgentCapability, symbol?: string): string {
  const label = cap.label.trim();
  if (cap.arg_mode === "inline") {
    const code = (symbol || "").trim();
    if (!code) return ""; // 缺标的：不可发送，调用方必须先收集
    return `查 ${code} 的${label.replace(/（.*?）/g, "")}`;
  }
  if (cap.group === "analysis") {
    return `用「${label}」框架帮我分析一下我的持仓`;
  }
  return `我的${label.replace(/（.*?）/g, "")}怎么样？`;
}

/**
 * 能力卡是否「需连接但还没连」（#1679）：此时点卡片**不该**发问句，该去连接。

 * 判据只在后端（`requires_connection` + `connected`）：前端不猜哪个能力要授权。
 * 已连接 / 平台凭据的能力返回 false（照常点即问）。
 */
export function needsConnection(cap: AgentCapability): boolean {
  return Boolean(cap.requires_connection) && cap.connected === false;
}

/** 「去连接」跳数据连接页的地址（带 provider 直达那张卡）。 */
export function connectPath(cap: AgentCapability): string {
  const provider = cap.requires_connection ?? "";
  return provider
    ? `/settings/mcp-connections?provider=${encodeURIComponent(provider)}`
    : "/settings/mcp-connections";
}

/** 「去连接」入口的文案：「需连接 万得」（服务名由后端给，前端不硬编码）。 */
export function connectLabel(cap: AgentCapability): string {
  const name = cap.connection_name || cap.requires_connection || "";
  return name ? `需连接 ${name}` : "需连接";
}

/** 6 位基金代码 / MGR_ 经理码的轻量校验（就地填参时用，挡住明显畸形输入）。 */
export function isValidSymbol(symbol: string): boolean {
  const s = (symbol || "").trim();
  return /^\d{6}$/.test(s) || /^MGR_\w+$/.test(s);
}

/**
 * 触发词匹配：输入与能力名互相命中则给出相关度（命中触发词权重最高）。
 * 供对话中浮现（#3744）复用，也是 #3743 抽屉搜索的匹配核心。
 * 纯函数、无副作用、返回按相关度降序（同分保持清单原序）。
 *
 * 双向包含：用户搜「基金」要能命中「天天基金详情」这类长能力名——即
 * **能力名包含输入**；反过来输入「查基金风格」也能命中短触发词「基金」，
 * 即**输入包含能力名**。只做后者的旧实现让模糊搜索几乎完全失效。
 */
export function relevance(cap: AgentCapability, input: string): number {
  const text = (input || "").trim().toLowerCase();
  if (!text) return 0;
  let score = 0;
  for (const t of cap.triggers) {
    const kw = (t || "").trim().toLowerCase();
    if (!kw) continue;
    if (kw.includes(text)) score += 3; // 能力名包含输入：短词搜长名（主路径）
    if (text.includes(kw)) score += 2; // 输入包含完整触发词：整句搜短名
  }
  if (cap.label) {
    const label = cap.label.toLowerCase();
    if (label.includes(text)) score += 2;
    if (text.includes(label)) score += 1;
  }
  if (cap.hint && cap.hint.toLowerCase().includes(text)) score += 1;
  return score;
}

/** 按相关度筛出前 N 个能力（只返回有命中的，score>0；同分按原序）。 */
export function topMatches(
  caps: readonly AgentCapability[],
  input: string,
  limit = 3
): AgentCapability[] {
  return caps
    .map((cap, index) => ({ cap, index, score: relevance(cap, input) }))
    .filter(x => x.score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .slice(0, limit)
    .map(x => x.cap);
}

/** 按分组归类，保持组内清单原序（后端已按 group,key 排序）。 */
export function groupCapabilities(
  caps: readonly AgentCapability[]
): { group: string; items: AgentCapability[] }[] {
  const groups: { group: string; items: AgentCapability[] }[] = [];
  for (const cap of caps) {
    let bucket = groups.find(g => g.group === cap.group);
    if (!bucket) {
      bucket = { group: cap.group, items: [] };
      groups.push(bucket);
    }
    bucket.items.push(cap);
  }
  groups.sort((a, b) => {
    const ai = GROUP_ORDER.indexOf(a.group);
    const bi = GROUP_ORDER.indexOf(b.group);
    return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
  });
  return groups;
}
