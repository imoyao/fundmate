/**
 * 对话消息的展示层格式化（纯函数，零 Vue 依赖）。
 *
 * 从 index.vue 抽出的原因：这些函数原先夹在模板与请求编排之间，既不能单测、
 * 也让 index.vue 的 script 段看不清「到底做了几件事」。这里每个函数只回答一个
 * 展示问题（文本怎么洗、单元格怎么排、颜色怎么给、错误怎么说），全部可用
 * vitest 直接钉住（见 `__tests__/agentChatFormat.spec.ts`）。
 */

import type {
  AgentBlock,
  AgentFeedbackRating,
  AgentProvenance,
  AgentTableColumnKind,
  AgentTextBlock,
  AgentTraceRow,
  AgentTurn,
  AgentTurnUsage
} from "@/api/agent";
import { formatAmount } from "@/utils/currency";

/** 展示层消息（role 与三态 type 解耦：error type 与网络层错误都渲染成 error 气泡） */
export type ChatMessage = {
  /**
   * 稳定 id（#3757）：消息动作条、后续反馈与「重新生成」共用寻址。
   * 由 useAgentChat 统一分配；回放历史也发一个本地 id（后端只存 user/assistant 文本）。
   */
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
  data?: Record<string, unknown>;
  blocks?: AgentBlock[];
  /** 本轮数据依据（D175）：工具调用 + 相关基金代码；与思考一样不落库、不进剪贴板 */
  provenance?: AgentProvenance;
  /**
   * 服务端消息 id（#3760）：重新生成 / 反馈的服务端寻址键。
   *
   * 与本地 `id` 分开：本地 id 是渲染 key（回放时也发一个），服务端 id 才是
   * 「这一轮在库里是哪一条」——重新生成要拿它去指认目标。`cancelled` 轮不带。
   */
  serverId?: string;
  /**
   * 我在服务端对这条回答的赞踩（like / dislike）。
   *
   * **只由「读回」路径回填**（回放历史会话时 `listAgentFeedback` 一次取回整段会话）：
   * 刷新 / 重进历史后按钮要照旧亮着。点击后的就地态在 `AgentMessageActions` 内部，
   * 不写回这里（否则失败回滚还得同步两份状态）。
   */
  rating?: AgentFeedbackRating;
  /**
   * 被重新生成替换掉的**旧回答**（#3760，最旧在前）。
   *
   * 服务端落在 `agent_session.messages[].variants`；前端只做展示（折叠面板），
   * 不参与复制口径——剪贴板里恒是当前这条回答。
   */
  variants?: string[];
  /**
   * 本轮模型思考（#3518）：句级流式、已过服务端护栏，默认折叠展示。
   *
   * **只在本轮内存里存在**——服务端 `agent_session.messages` 只存 `{user, assistant}`
   * 两段原文，思考不落库，刷新页面后消失（刻意的：思考不是答案，不该成为可回放的
   * 历史资产，也省掉一次迁移）。`turn` 到达覆盖正文时必须把已收到的思考带过去，
   * 否则权威结果一到面板就整块消失（见 useAgentChat 的 onTurn）。
   */
  thinking?: string;
  /**
   * 本轮用量（#3759）：token 数 + 命中缓存的 token 数。
   * 服务端信封没给时**整个字段缺省**（不是 {tokens: 0}）——展示层据此留空、不显示 0。
   */
  usage?: AgentTurnUsage;
  /** 当前会话累计 token（含本轮，服务端按 agent_trace 求和） */
  sessionTokens?: number;
  /** 本轮实际使用的模型名 */
  model?: string;
  /** 本轮上游耗时合计 ms */
  latencyMs?: number;
};

/**
 * 尚未分配 id 的消息草稿。
 *
 * `turnToMessage` 保持纯函数（同信封同渲染），随机 id 交给编排层发；
 * 这样流式中间态被权威 `turn` 整条替换时，id 仍由 useAgentChat 盯着不换。
 */
export type ChatMessageDraft = Omit<ChatMessage, "id">;

/**
 * 服务端一轮信封 → 展示层消息（纯函数）。
 *
 * 为什么独立成函数：非流式（`POST /api/agent/chat/`）与流式
 * （`POST /api/agent/chat/stream/` 的 `turn` 事件）拿到的是**同一个信封**，
 * 渲染口径必须一致——否则「同一轮回答在两条路径下长得不一样」。
 * 故两条路径共用本函数，不各写一遍。
 */
export function turnToMessage(turn: AgentTurn): ChatMessageDraft {
  // 服务端消息 id（#3760）：cancelled 轮没有（那一轮从未发生，见后端 attach_message_id）
  const serverId = turn.type === "cancelled" ? undefined : turn.message_id;
  // 历史分支（#3760）：只有重新生成过的轮次才有，服务端回传的是纯文本数组
  const variants =
    turn.type !== "cancelled" &&
    Array.isArray(turn.variants) &&
    turn.variants.length
      ? turn.variants.map(v => stripEmoji(String(v)))
      : undefined;
  const meta = usageMetaOf(turn);
  if (turn.type === "error") {
    return {
      role: "error",
      content: stripEmoji(turn.content),
      serverId,
      variants,
      ...meta
    };
  }
  if (turn.type === "result") {
    return {
      role: "assistant",
      content: stripEmoji(turn.content),
      data: isScalarRecord(turn.data) ? turn.data : undefined,
      blocks:
        Array.isArray(turn.blocks) && turn.blocks.length
          ? sanitizeBlocks(turn.blocks)
          : undefined,
      serverId,
      variants,
      ...meta,
      provenance: sanitizeProvenance(turn.provenance)
    };
  }
  // clarify / cancelled：纯文本
  return {
    role: "assistant",
    content: stripEmoji(turn.content),
    serverId,
    variants,
    ...meta
  };
}

/**
 * 信封上的用量元数据 → 展示层字段（#3759，纯函数）。
 *
 * 为什么要逐字段判 valid 而不是整块照搬：服务端字段是可选的（零模型调用的轮次
 * 没有），而 `0` 与「没有」在展示口径上不同——这里只收**非负整数**，其余一律
 * 省略，前端因此不会渲染出「本轮 0 tokens」这种假数字。
 */
function usageMetaOf(turn: AgentTurn): Partial<ChatMessageDraft> {
  const out: Partial<ChatMessageDraft> = {};
  const usage = turn.usage;
  // tokens <= 0 视同「没有数据」：上游没回 usage 时服务端只能给 0，渲染成
  // 「本轮 0 tokens」是假数字（那一轮其实可能烧了 token，只是我们没拿到数）。
  if (usage && Number.isFinite(usage.tokens) && usage.tokens > 0) {
    out.usage = {
      tokens: usage.tokens,
      cached:
        Number.isFinite(usage.cached) && usage.cached >= 0 ? usage.cached : 0
    };
  }
  if (typeof turn.model === "string" && turn.model) out.model = turn.model;
  if (typeof turn.latency_ms === "number" && turn.latency_ms >= 0) {
    out.latencyMs = turn.latency_ms;
  }
  if (typeof turn.session_tokens === "number" && turn.session_tokens >= 0) {
    out.sessionTokens = turn.session_tokens;
  }
  return out;
}

/**
 * 用量小字（#3759）：「本轮 X tokens · 本次会话 Y tokens」。
 *
 * 无数据 ⇒ 返回空串（调用方据此不渲染那一行）：**不显示 0**——「本轮 0 token」
 * 与「这一轮没有用量数据」是两件事，前者会让人以为模型白答了。
 * 千分位用 `toLocaleString("zh-CN")`：与全站金额口径同源，8 500 比 8500 好读。
 */
export function usageNoteText(
  usage?: AgentTurnUsage,
  sessionTokens?: number
): string {
  if (!usage || !Number.isFinite(usage.tokens) || usage.tokens <= 0) return "";
  const round = usage.tokens.toLocaleString("zh-CN");
  if (typeof sessionTokens !== "number" || !Number.isFinite(sessionTokens)) {
    return `本轮 ${round} tokens`;
  }
  return `本轮 ${round} tokens · 本次会话 ${sessionTokens.toLocaleString("zh-CN")} tokens`;
}

/**
 * 流式小节 → 展示层块（D144）。
 *
 * 服务端流式只推**文本类**小节（summary / text / risk）——行级表格块要等整篇
 * 落库后由权威 `turn` 事件带回（前端以权威块为准）。
 * 未知类型一律降级成 `text` 块：渲染层不认识就当普通段落，别丢内容。
 *
 * 返回类型是 `AgentTextBlock`（窄类型）而非 `AgentBlock`：本函数**永不**返回
 * 表格块，用宽类型会让调用方拿到一个「可能有 `text` 也可能没有」的联合类型
 * （TS 随即报 `text` 不存在）。
 */
export function toStreamBlock(block: {
  type: string;
  text: string;
}): AgentTextBlock {
  // trim 与后端 parse_narrative_blocks 同口径（那里的文本块是 strip 过的）——
  // 不 trim 的话流式中间态的块会带着换行/缩进，与最终权威块长得不一样。
  const text = stripEmoji(block.text).trim();
  if (block.type === "summary") return { type: "summary", text };
  if (block.type === "risk") return { type: "risk", text };
  return { type: "text", text };
}

/**
 * 全站禁 Emoji 是硬约定但没有 lint 兜底，模型输出在这里剔除（AGENTS.md 前端约束）。
 *
 * 正则写在函数内而非模块级常量：带 `g` 的标志位正则是有状态的（lastIndex），
 * 复用同一个实例会在 `replace` 之外（如 `test`）留下脏游标——这里虽然只做
 * replace，但没有必要为省一次字面量构造埋这个坑。
 */
export function stripEmoji(text: string): string {
  return text.replace(
    /[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}\u{200D}]/gu,
    ""
  );
}

/** blocks 双保险：后端已剔 Emoji，文本块与表格字符串单元格在此再兜底一次 */
export function sanitizeBlocks(blocks: AgentBlock[]): AgentBlock[] {
  return blocks.map(b => {
    if (b.type === "table") {
      return {
        ...b,
        rows: b.rows.map(row => {
          const clean: Record<string, string | number | boolean | null> = {};
          for (const [k, v] of Object.entries(row)) {
            clean[k] = typeof v === "string" ? stripEmoji(v) : v;
          }
          return clean;
        })
      };
    }
    return { ...b, text: stripEmoji(b.text) };
  });
}

/** 角色标签：用户消息不署名（气泡靠右已足够表达），错误态说人话叫「服务提示」 */
export function roleLabel(role: ChatMessage["role"]): string {
  if (role === "user") return "";
  return role === "error" ? "服务提示" : "账本精灵";
}

/** 指标 chips 只展示扁平标量记录；嵌套/数组结构只走自然语言，避免渲染出 [object Object] */
export function isScalarRecord(
  v: unknown
): v is Record<string, string | number | boolean | null> {
  if (typeof v !== "object" || v === null || Array.isArray(v)) return false;
  return Object.values(v).every(
    val => val === null || ["string", "number", "boolean"].includes(typeof val)
  );
}

/**
 * 溯源字段清洗（D175）：后端已脱敏，前端再收口一次展示口径。
 *
 * 基金代码只认 6 位数字——它与详情跳转直接相连，宁可少给一个入口，
 * 也不能把金额/比例拼成 `/fund/xxxxxx` 的死链。空结果退回 undefined，
 * 组件据此不渲染面板，老后端不带该字段时行为完全不变。
 */
export function sanitizeProvenance(
  value: AgentProvenance | undefined
): AgentProvenance | undefined {
  if (!value) return undefined;

  const calls: AgentProvenance["tool_calls"] = [];
  for (const call of Array.isArray(value.tool_calls) ? value.tool_calls : []) {
    if (!call || typeof call.name !== "string" || !call.name) continue;
    const params: Record<string, string> = {};
    for (const [key, raw] of Object.entries(call.params ?? {})) {
      params[key] = String(raw).slice(0, 60);
    }
    calls.push({
      name: stripEmoji(call.name).slice(0, 60),
      params,
      status: typeof call.status === "string" ? call.status : ""
    });
  }

  const relatedFunds = (
    Array.isArray(value.related_funds) ? value.related_funds : []
  )
    .filter(
      (code): code is string => typeof code === "string" && /^\d{6}$/.test(code)
    )
    .slice(0, 6);

  if (!calls.length && !relatedFunds.length) return undefined;
  return { tool_calls: calls.slice(0, 8), related_funds: relatedFunds };
}

/** 表格单元格展示：数值千分位 2 位小数（数字格式规范），字符串原样，空值统一 — */
export function formatCell(
  v: string | number | boolean | null | undefined
): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "number") return formatAmount(v);
  return String(v);
}

/** 历史 trace 一行的摘要（D176）：时间轴用一行说清「第几轮 · 查了什么 · 多久 · 多少 token」 */
export function traceRowSummary(row: AgentTraceRow): string {
  const tool = row.tool_name || row.intent || "—";
  const ms = typeof row.latency_ms === "number" ? `${row.latency_ms}ms` : "—";
  const tokens = typeof row.tokens === "number" ? `${row.tokens} tokens` : "—";
  return `第 ${row.turn} 轮 · ${tool} · ${ms} · ${tokens}`;
}

/** 历史 trace 的脱敏参数压成一行；只露前 3 项，避免时间轴变成 JSON dump */
export function traceParamsText(row: AgentTraceRow): string {
  return Object.entries(row.tool_params || {})
    .slice(0, 3)
    .map(([key, val]) => `${key}=${String(val)}`)
    .join(" · ");
}

/**
 * 消息动作条的复制文本（#3757，纯函数）。
 *
 * 口径与「屏幕上看到的答案」一致：
 * - user / error：原文；
 * - assistant 有块：只取块（正文里带【结论】等契约标记，渲染时本就不外显），
 *   表格按行列排成制表符文本（数值走 formatCell，与单元格显示一致）；
 * - assistant 无块：正文照抄；
 * - 指标 chips：`label: value`，值用 String 与 chips 显示同源；
 * - thinking **永不**进入剪贴板（它是过程，不是答案）。
 */
export function messageToCopyText(message: ChatMessage): string {
  if (message.role !== "assistant") return message.content;

  const lines: string[] = [];
  if (message.blocks?.length) {
    for (const block of message.blocks) {
      if (block.type !== "table") {
        lines.push(block.text);
        continue;
      }
      lines.push(block.columns.map(col => col.label).join("\t"));
      for (const row of block.rows) {
        lines.push(
          block.columns.map(col => formatCell(row[col.key])).join("\t")
        );
      }
      if (block.truncated) lines.push("仅展示前 50 行");
    }
  } else if (message.content) {
    lines.push(message.content);
  }

  if (message.data && isScalarRecord(message.data)) {
    for (const [key, val] of Object.entries(message.data)) {
      lines.push(`${key}: ${String(val)}`);
    }
  }
  return lines.join("\n");
}

/** 行级盈亏语义色（#1712）：kind='pnl' 列按正负染涨红跌绿，0 / 非数值 / 汇总值不染 */
export function cellClass(
  v: string | number | boolean | null | undefined,
  kind: AgentTableColumnKind
): string {
  if (kind !== "pnl") return "";
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n) || n === 0) return "";
  return n > 0 ? "msg__cell--rise" : "msg__cell--fall";
}

/**
 * 超时判定（与 describeError 同源，单独导出给「超时也要取消后端」用）：
 * 前端不再等待 ≠ 后端该继续算——超时分支必须补一次取消，否则整轮还在服务端跑。
 *
 * 两条路径的超时信号不同，**都要认**：
 * - axios：`code === "ECONNABORTED"` 或文案含 timeout；
 * - fetch 流式：自己抛的 `AgentStreamError(408)`——靠 `response.status` 判定
 *   （它的 message 是中文「请求超时…」，不含 timeout 字样）。
 */
export function isTimeout(e: unknown): boolean {
  const err = e as {
    code?: string;
    message?: string;
    response?: { status?: number };
  };
  if (err?.code === "ECONNABORTED" || /timeout/i.test(err?.message ?? "")) {
    return true;
  }
  return err?.response?.status === 408;
}

/**
 * 错误信封 → 可读文案；401/403 由全局拦截器统一提示，这里返回空串表示不入聊天气泡。
 *
 * 超时单独识别（后端单轮可达 60s+，前端也会等到超时）：此时说「请求失败」会
 * 误导用户以为链路坏了，实际只是模型想久了。
 */
export function describeError(e: unknown): string {
  const err = e as {
    code?: string;
    message?: string;
    response?: { status?: number; data?: { message?: string } };
  };
  if (isTimeout(e))
    return "请求超时：精灵思考时间过长，请稍后重试。问题已保留在输入框，账本数据未受影响，可直接重发。";
  const status = err?.response?.status;
  if (status === 401 || status === 403) return "";
  const backendMsg = err?.response?.data?.message;
  if (status === 429)
    return (
      backendMsg || "操作过于频繁，请稍后再试。问题已保留在输入框，可直接重发。"
    );
  if (status === 503)
    return (
      backendMsg ||
      "AI 服务暂时繁忙，请稍后重试。问题已保留在输入框，账本数据未受影响，可直接重发。"
    );
  return (
    backendMsg ||
    "请求失败，请稍后重试。问题已保留在输入框，账本数据未受影响，可直接重发。"
  );
}

/** 用户主动停止（abort 触发）——与超时 / 失败分流：停止不弹错误气泡（验收 1）
 *
 * 两条传输路径的取消信号不同，**都要认**：
 * - axios（非流式）：`code === "ERR_CANCELED"` 或文案含 cancel；
 * - fetch + ReadableStream（流式）：浏览器抛 `DOMException`，`name === "AbortError"`
 *   （文案是「The operation was aborted.」，不含 cancel）——漏认它会让「点停止」
 *   变成一个错误气泡，正是 #1714 验收 1 明令禁止的。
 */
export function isCancelled(e: unknown): boolean {
  const err = e as { code?: string; message?: string; name?: string };
  if (err?.code === "ERR_CANCELED" || /cancel/i.test(err?.message ?? ""))
    return true;
  return err?.name === "AbortError";
}

/**
 * 把服务端读回的 `{message_id: rating}` 贴到消息上（#3758 读回，2026-12-19）。
 *
 * 键是**服务端**消息 id（`serverId`）—— 本地 `id` 每次回放都重新发一个，拿它当键
 * 永远对不上（这正是「刷新后不记得你点过什么」的原因）。纯函数，便于单测。
 */
export function applyFeedbackRatings(
  messages: ChatMessage[],
  ratings: Record<string, AgentFeedbackRating>
): ChatMessage[] {
  return messages.map(m => {
    const rating = m.serverId ? ratings[m.serverId] : undefined;
    return rating ? { ...m, rating } : m;
  });
}
