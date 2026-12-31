import { http } from "@/utils/http";

// LLM 单轮内部可能多次调用模型（决策轮 + 叙事轮，单次可达 60s + 重试），
// 全局 axios 超时 10s 不够，同 ocr.ts 单独放宽。
//
// 200s 而不是 120s（2026-12-01）：后端最坏路径是「决策 60s → 退避 → 重试 60s →
// 叙事 60s」≈ 180s+，120s 会在慢路径上必然超时。超时只断开浏览器连接、
// 不会让后端停手，于是用户看到「请求超时」而服务端还在烧 token、还会把整轮落库
// （见 send() 的 isTimeout 分支：超时同样补一次取消）。
const CHAT_TIMEOUT = 200000;

/** 单轮 token 用量（#3759）：`cached` 是其中命中的前缀缓存数（不做金额换算） */
export type AgentTurnUsage = {
  tokens: number;
  cached: number;
};

/**
 * turn 信封上的用量元数据（#3759）：本轮 token / 会话累计 / 模型名 / 上游耗时。
 *
 * 全部可选：**只有真发生过模型调用的轮次才有**（输入侧护栏拦截的轮次零调用、
 * 不写这些字段）。前端无数据时留空、不显示 0。
 */
export type AgentTurnMeta = {
  /** 本轮用量（决策 + 叙事各次调用之和） */
  usage?: AgentTurnUsage;
  /** 本轮实际使用的 agent 档模型名 */
  model?: string;
  /** 本轮上游耗时合计 ms */
  latency_ms?: number;
  /** 当前会话累计 token（服务端按 agent_trace 求和，含本轮） */
  session_tokens?: number;
};

/** 澄清态：模型信息不足，content 即追问文本 */
export type AgentClarifyTurn = AgentTurnMeta & {
  type: "clarify";
  content: string;
  missing_params: string[];
  /** 服务端权威会话 id（S2）：前端只回带 id，状态由后端持有 */
  session_id: string;
  /** 本轮消息的稳定 id（#3760）：重新生成 / 反馈共用寻址（取消轮不带） */
  message_id?: string;
  /** 被重新生成替换掉的旧回答（#3760，最旧在前）；只有重生成过的轮次才带 */
  variants?: string[];
};

/** 表格列语义 kind（#1712）：'pnl' 列前端按正负染涨跌色（行级语义），'plain' 不染 */
export type AgentTableColumnKind = "plain" | "pnl";

/**
 * 文本类块（结论 / 明细 / 风险提示）。
 *
 * 单独抽出来是因为「只有文本、没有行级表格」的场合需要一个**带 `text` 字段**
 * 的窄类型：`AgentBlock` 是联合类型，直接用它接收流式小节时 TS 会说
 * `text` 不存在（表格变体没有该字段）——而流式小节**永远**是文本类
 * （表格块要等整篇落库后由权威 `turn` 事件带回）。
 */
export type AgentTextBlock =
  | { type: "summary"; text: string }
  | { type: "text"; text: string }
  | { type: "risk"; text: string };

/**
 * 结构化叙事块（#1712）：后端 parse_narrative_blocks 把【结论】/【明细】/【风险提示】
 * 三小节解析为块，行级工具数据组装成表格块；blocks 缺失 / 为 null / 空数组时
 * 前端回退纯文本气泡（契约漂移降级，见后端 narrative_blocks.py 模块注释）。
 */
export type AgentBlock =
  | AgentTextBlock
  | {
      type: "table";
      columns: Array<{
        key: string;
        label: string;
        kind: AgentTableColumnKind;
      }>;
      rows: Array<Record<string, string | number | boolean | null>>;
      truncated: boolean;
    };

/**
 * 回答溯源（D175）：本轮查了哪些工具、工具出参里有哪些基金代码。
 *
 * 刻意不含工具返回值原文——`data` 可能带账户/持仓隐私，溯源只给可展示的
 * 工具名、脱敏参数与公开基金代码。字段全部可缺省：老后端/降级路径不带，
 * 前端直接不渲染面板（向前兼容）。
 */
export type AgentProvenance = {
  tool_calls: Array<{
    name: string;
    params: Record<string, string>;
    status: string;
  }>;
  related_funds: string[];
};

/** 结果态：content 为自然语言总结，data 为工具返回的标量指标 */
export type AgentResultTurn = AgentTurnMeta & {
  type: "result";
  content: string;
  data: Record<string, unknown>;
  /** 结构化块（可缺省：后端解析失败降级时不带，见 narrative_blocks.py） */
  blocks?: AgentBlock[] | null;
  /** 本轮数据来源（D175，可缺省；非流式与流式 turn 同体） */
  provenance?: AgentProvenance;
  /** 服务端权威会话 id（S2）：前端只回带 id，状态由后端持有 */
  session_id: string;
  /** 本轮消息的稳定 id（#3760）：重新生成 / 反馈共用寻址 */
  message_id?: string;
  /** 被重新生成替换掉的旧回答（#3760，最旧在前）；只有重生成过的轮次才带 */
  variants?: string[];
};

/** 错误态：工具两轮失败等，content 为可读错误说明 */
export type AgentErrorTurn = AgentTurnMeta & {
  type: "error";
  content: string;
  session_id: string;
  /** 本轮消息的稳定 id（#3760）：重新生成 / 反馈共用寻址 */
  message_id?: string;
  /** 被重新生成替换掉的旧回答（#3760，最旧在前） */
  variants?: string[];
};

/** 取消态（#1714 L2）：服务端在检查点提前收尾，该轮不落库（从未发生语义） */
export type AgentCancelledTurn = AgentTurnMeta & {
  type: "cancelled";
  content: string;
  /** 取消轮不挂 message_id：那一轮从未发生（见后端 turn_messages.attach_message_id） */
  session_id: string;
};

export type AgentTurn =
  AgentClarifyTurn | AgentResultTurn | AgentErrorTurn | AgentCancelledTurn;

/** POST /api/agent/chat/ 成功信封（错误信封为 {data, message, error_code}） */
export type AgentChatResponse = {
  data: AgentTurn;
  message: string;
};

/**
 * 深度思考档位（D145）：本轮要不要让模型「先想再答」。
 *
 * - `auto`：跟服务端默认（= 本字段引入前的行为，缺省值）
 * - `fast`：显式关思考——实测首字 27.7s → 1.5s（doubao 档实测值）
 * - `deep`：显式开思考——更 thorough，但首字可能到 20~50s
 *
 * 为什么是三档而不是开关两态：档位是**对外契约**（后端 `thinking` 是上游两态），
 * 将来若要加中间档（如「先想 3 秒再答」）不必改上游协议。
 */
export type AgentThinkingMode = "auto" | "fast" | "deep";

export type AgentChatRequest = {
  /** 本轮用户输入 */
  message: string;
  /** 会话 id（服务端生成；首轮不传，之后回带响应里的 session_id） */
  session_id?: string;
  /** 分析目标（仅新建会话时生效），缺省后端用默认值 */
  goal?: string;
  /** 本轮请求 id（前端生成、随机且唯一）：取消端点按轮定向取消，首轮也可取消 */
  turn_id?: string;
  /** 本轮思考档位（缺省 auto = 服务端默认，与本字段引入前完全一致） */
  thinking?: AgentThinkingMode;
  /** 重新生成的目标消息 id（#3760）：给出后 message 可留空，服务端按该条用户原话重跑 */
  regenerate_id?: string;
};

/** 单轮对话（尾斜杠端点，需登录；限流/熔断/预算/轮次四道闸都在服务端）。
 * signal（#1714 L1）：停止按钮 abort 后请求立即断开，UI 即刻回空闲；
 * 服务端是否提前收尾由 cancel 端点的标志决定（协作式取消，两层解耦） */
export function agentChat(payload: AgentChatRequest, signal?: AbortSignal) {
  return http.request<AgentChatResponse>(
    "post",
    "/api/agent/chat/",
    { data: payload, signal },
    { timeout: CHAT_TIMEOUT }
  );
}

/** 取消端点成功信封：turn 寻址时 session_id 可能为 null（该轮尚未登记归属，见后端注释） */
export type AgentCancelResponse = {
  data: { session_id: string | null; turn_id?: string };
  message: string;
};

/** 标记本轮 / 本会话取消（#1714 L2）：正在跑的轮次在服务端下一检查点收尾，不再烧后续模型调用。
 *
 * 优先按 turn_id 寻址（首轮还没有 session_id 时也能取消）；session_id 保留给旧路径。
 * 前端 fire-and-forget 调用（abort 已保证本地体验，此调用失败静默） */
export function agentCancel(payload: {
  session_id?: string;
  turn_id?: string;
}) {
  return http.request<AgentCancelResponse>("post", "/api/agent/chat/cancel/", {
    data: payload
  });
}

// —— 历史会话（#1719 历史栏读路径）——

/** 历史栏列表项：**不含 messages**，preview 为末条用户输入截断（60 字），行体积与会话长度无关 */
export type AgentSessionItem = {
  session_id: string;
  /** 会话标题 = 首条用户输入（创建时固化，不随压缩裁剪漂移）；存量行可能为空 */
  title: string;
  /** 分析目标（服务端缺省值统一为默认目标，故不再当标题用） */
  goal: string;
  preview: string;
  turn_count: number;
  created_at: string | null;
  updated_at: string | null;
};

/** GET /api/agent/sessions/ 成功信封（分页家规 {data,total,page,per_page}） */
export type AgentSessionListResponse = {
  data: AgentSessionItem[];
  total: number;
  page: number;
  per_page: number;
  message: string;
};

/**
 * 单会话详情里的一轮（#1719 回放；#3760 起带稳定 id 与历史分支）。
 *
 * `id` 是服务端生成的消息 id（存量行已由启动期迁移补齐）——它让「回放后的历史回答」
 * 也能被重新生成 / 反馈寻址；`variants` 是被重新生成替换掉的旧回答（最旧在前）。
 */
export type AgentSessionMessage = {
  id?: string;
  user: string;
  assistant: string;
  variants?: string[];
};

/** 单会话详情：messages 为原文轮次（#3760 起为带 id 的可寻址列表），供历史栏点击后回放 */
export type AgentSessionDetail = {
  session_id: string;
  title: string;
  goal: string;
  turn_count: number;
  created_at: string | null;
  updated_at: string | null;
  messages: AgentSessionMessage[];
};

export type AgentSessionDetailResponse = {
  data: AgentSessionDetail;
  message: string;
};

/** 消息赞踩反馈的二元取值（#3758 P1）：只做二元，不做量表、不收文字原因 */
export type AgentFeedbackRating = "like" | "dislike";

/** POST /api/agent/feedback/ 成功信封（服务端幂等 upsert：同一消息只一行，重复提交改这一行） */
export type AgentFeedbackResponse = {
  data: { session_id: string; message_id: string; rating: AgentFeedbackRating };
  message: string;
};

/**
 * 提交消息赞踩反馈（#3758 P1）。
 *
 * `message_id` 取**服务端**消息 id（`ChatMessage.serverId`，即 turn 信封的
 * `message_id`）——前端本地 id 每次回放都会重新发一个，拿它当键就永远对不上
 * 「刷新后回填」，故 2026-12-19 起改口径（读回见 `listAgentFeedback`）。
 * 唯一键是 (user_id, message_id)，重复提交 / 换赞踩都只影响同一行；
 * 会话归属由服务端校验（他人 / 不存在的 session_id 一律 404）。
 */
export function submitAgentFeedback(payload: {
  session_id: string;
  message_id: string;
  rating: AgentFeedbackRating;
}) {
  return http.request<AgentFeedbackResponse>("post", "/api/agent/feedback/", {
    data: payload
  });
}

/** DELETE /api/agent/feedback/ 成功信封：`withdrawn: false` = 本来就未表态（幂等，不报 404） */
export type AgentFeedbackWithdrawResponse = {
  data: { message_id: string; withdrawn: boolean };
  message: string;
};

/**
 * 撤销本人对某条消息的赞踩（用户 2026-12-19：误点一次也要能撤销）。
 *
 * 幂等：本来就未表态时服务端返回 `withdrawn: false` 且 2xx，调用方按「已回到未表态」
 * 处理即可。归属由服务端按当前登录者过滤（他人的行删不了）。
 */
export function withdrawAgentFeedback(messageId: string) {
  return http.request<AgentFeedbackWithdrawResponse>(
    "delete",
    "/api/agent/feedback/",
    { params: { message_id: messageId } }
  );
}

/** GET /api/agent/feedback/?session_id=… 成功信封：{message_id: rating} */
export type AgentFeedbackListResponse = {
  data: {
    session_id: string;
    ratings: Record<string, AgentFeedbackRating>;
  };
  message: string;
};

/**
 * 读回本人在某会话里已表态的赞踩（2026-12-19 用户「加上」：刷新 / 回放后按钮照旧亮着）。
 *
 * 一次按**会话**取回整张 map（不是每个按钮各查一次）；归属由服务端校验
 * （他人 / 不存在的 session_id 404）。
 */
export function listAgentFeedback(sessionId: string) {
  return http.request<AgentFeedbackListResponse>(
    "get",
    "/api/agent/feedback/",
    {
      params: { session_id: sessionId }
    }
  );
}

/** 本人历史会话列表（按更新时间倒序；他人会话在服务端即不可见）。
 * q 为标题关键词（服务端只匹配 title，空串等于不过滤；转义与长度上限在服务端收口） */
export function listAgentSessions(params?: {
  page?: number;
  per_page?: number;
  q?: string;
}) {
  return http.request<AgentSessionListResponse>("get", "/api/agent/sessions/", {
    params
  });
}

/** 单会话详情（越权 / 不存在统一 404，全局拦截器提示） */
export function getAgentSession(sessionId: string) {
  return http.request<AgentSessionDetailResponse>(
    "get",
    `/api/agent/sessions/${sessionId}/`
  );
}

/** 历史决策 trace 行（D176）：agent_trace 的脱敏投影，不含工具返回值原文 */
export type AgentTraceRow = {
  id: number;
  turn: number;
  intent: string;
  tool_name: string | null;
  tool_params: Record<string, string>;
  latency_ms: number | null;
  tokens: number;
  status: string;
  blocked: boolean;
  guard_hits: string[];
  created_at: string | null;
};

export type AgentTraceResponse = {
  data: AgentTraceRow[];
  message: string;
};

/** 单会话决策时间轴（只读；越权 / 不存在 404，与会话详情同口径） */
export function getAgentTraces(sessionId: string) {
  return http.request<AgentTraceResponse>(
    "get",
    `/api/agent/sessions/${sessionId}/traces/`
  );
}

/** 删除本人历史会话（2026-11 用户反馈「历史记录无法删除」）。
 *
 * 服务端语义：连同该会话的决策 trace 一并删除；不存在 / 他人会话一律 404
 * （404 表示「本次请求没删掉任何东西」，调用方不必区分已删过与从不存在）。
 * 前端只在 2xx 时从列表移除条目，故 404 走统一的错误提示即可。 */
export function deleteAgentSession(sessionId: string) {
  return http.request<{
    data: { session_id: string; deleted: boolean };
    message: string;
  }>("delete", `/api/agent/sessions/${sessionId}/`);
}

/** 长期记忆条目（D149）。`value` 已在服务端反序列化：列表键是数组，其余是字符串。 */
export type AgentMemoryItem = {
  id: number;
  /** 白名单键：answer_style / focus_dimension / avoid_topics / self_profile */
  key: string;
  /** 服务端给的中文标签（回答风格 / 关注维度 / 避免话题 / 自我描述） */
  label: string;
  value: string | string[];
  source: "explicit" | "rule";
  hit_count: number;
  last_used_at: string | null;
  created_at: string | null;
};

/** 本人长期记忆列表（单用户上限 20 条，故不分页）。 */
export function listAgentMemories() {
  return http.request<{ data: AgentMemoryItem[]; message: string }>(
    "get",
    "/api/agent/memories/"
  );
}

/** 删除单条记忆；不属于本人一律 404（不泄露存在性）。 */
export function deleteAgentMemory(memoryId: number) {
  return http.request<{
    data: { memory_id: number; deleted: boolean };
    message: string;
  }>("delete", `/api/agent/memories/${memoryId}/`);
}

/** 清空本人全部记忆，返回删除条数；空表返回 0（幂等）。 */
export function clearAgentMemories() {
  return http.request<{
    data: { deleted: number };
    message: string;
  }>("delete", "/api/agent/memories/");
}

/**
 * 就地填参的槽位种类（2026-12-20）：由后端按参数名派生。
 * `text` = 自由文本（question/query…），其余是标的：用户说名称、后端换代码。
 * `opaque` = 上游内部编号（本地无从推断），输入框只做提示。
 */
export type AgentArgKind =
  "fund" | "manager" | "index" | "stock" | "advisor" | "opaque" | "text";

export type AgentArgParam = {
  name: string;
  kind: AgentArgKind;
  required?: boolean;
  /** 后端给的参数说明（`text` 模式直接拿它当占位符）。 */
  description?: string;
};

/**
 * Agent 能力条目（#3743）：后端单一真源 GET /api/agent/capabilities/ 的 DTO。
 * key 即真实可调用名（工具名 / Skill 名），展示名与触发词全部由后端派生。
 */
export type AgentCapability = {
  key: string;
  label: string;
  hint: string;
  group: string;
  /**
   * none=零参数点即发 / inline=就地填标的（名称或代码） /
   * text=就地填自由文本（输入原文即问句）/ context=当前页带参
   */
  arg_mode: "none" | "inline" | "text" | "context";
  /** `symbol` 保留一个版本做兼容（= 首个待填参数名）；`params` 是新形状。 */
  arg_schema: { symbol?: string; params?: AgentArgParam[] };
  triggers: string[];
  source: "tool" | "skill";
  boundary: string;
  is_new: boolean;
  icon_key: string;
  requires_flag: string | null;
  /**
   * 需先连接第三方服务才能用（#1679）：卡片 key，`null` = 平台凭据的能力，不用连。
   * 平台自带 Token 的服务不会挂这个字段（挂了会诱导用户去连一个不用连的服务）。
   */
  requires_connection: string | null;
  /** 该服务的展示名（「需连接 万得」）；平台能力为 `null`。 */
  connection_name: string | null;
  /** 该用户是否已连接（后端按当前登录用户读，未连接**不隐藏条目**，只标状态）。 */
  connected: boolean;
  /** 能力提供商中文名（低调展示，如「且慢」「万得」）；自有工具/Skill 为 `null`。 */
  provider_name?: string | null;
};

/** GET /api/agent/capabilities/ 信封（只读、鉴权；与用户无关但沿用全站鉴权）。 */
export type AgentCapabilitiesResponse = {
  data: {
    capabilities: AgentCapability[];
    group_labels: Record<string, string>;
    summary: { count: number; by_group: Record<string, number> };
  };
  message: string;
};

/** 能力清单：前端所有展示端（空态目录 / 抽屉 / 对话中浮现）共用这一份真源。 */
export function getAgentCapabilities() {
  return http.request<AgentCapabilitiesResponse>(
    "get",
    "/api/agent/capabilities/"
  );
}
