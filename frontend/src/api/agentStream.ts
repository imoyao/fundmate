/**
 * 账本精灵的**流式**对话客户端（D144 块级 SSE）。
 *
 * 为什么不能用 axios
 * ------------------
 * axios 的浏览器适配器基于 XHR，**不暴露响应体的流式读取**（`responseType:
 * "stream"` 只在 Node 端生效，浏览器端会被忽略并整包缓冲）。要边收边渲染只能用
 * 原生 `fetch` + `ReadableStream`。`EventSource` 也不行——它只支持 GET 且不能带
 * 请求体，而本端点是 POST（body 里有 message / session_id / turn_id）。
 *
 * 帧格式（后端 `services/ai_recognizer/chat_stream.py` 定契约）
 * -----------------------------------------------------------
 * - `event: meta`  → `{"session_id": "...", "model": "..."}`：第一个事件，首轮新建会话时
 *   客户端此时才知道会话 id；`model` 是 agent 档模型名（读配置即得）。
 *   **用量不在这里**（#3759）：`usage` / `latency_ms` 要等这一轮跑完才存在，
 *   提前放进 meta 只能是 0 或瞎猜——它们随 `turn` 事件到。
 * - `event: block` → `{"type": "summary|text|risk", "text": "..."}`：已定稿的
 *   叙事小节，**结论块先到**——这就是流式的收益。
 * - `event: thinking` → `{"type": "thinking", "text": "..."}`：模型思考增量
 *   （句级、已过服务端护栏；#3518）。**与正文分离**、默认折叠展示——它不是答案，
 *   但能让首字等待期（深度档中位 27.7s）有内容可看。
 * - `event: turn`  → 完整的一轮信封（clarify / result / error / cancelled），
 *   与 `POST /api/agent/chat/` 的 `data` 同构，**这是权威结果**（含行级表格块）。
 * - `event: error` → `{"message": "...", "error_code": 5004}`：服务端异常。
 * - `: keepalive`  → SSE **注释帧**（保活），按 SSE 规范客户端必须忽略。
 *
 * 解析器为什么单独抽成类
 * ---------------------
 * TCP 分片与「一帧」没有对应关系：一个 SSE 帧可能被切成多个 chunk 到达，多个帧
 * 也可能挤在一个 chunk 里。解析必须是**增量**的（有状态），纯函数做不到。故把
 * 「累积 + 切帧」收进 `SseParser`，让它可单测（`__tests__/agentStream.spec.ts`）。
 *
 * 降级路径
 * --------
 * `POST /api/agent/chat/` 保留为降级路径：当流式端点不存在（404 / 405，通常是
 * 后端还没升级到这个版本）时，调用方应回落到非流式端点。**只有这两种状态码
 * 可以回落**——它们意味着服务端根本没执行这轮；而 5xx / 429 等是「这轮可能已经
 * 跑了一半」，回落会重复消耗 token、可能留下两条回答。
 */

import { formatToken } from "@/utils/auth";
import { getActiveDemoUserId } from "@/utils/demoMode";
import { supabase } from "@/utils/supabase";
import type { AgentTurn } from "./agent";
import { SseParser, type AgentStreamFrame } from "./sseParser";

/**
 * SSE 帧解析器从 `sseParser.ts` 引入（并在此转出）。
 *
 * 为什么解析器不在本文件里：本模块顶层 import supabase（取 token），那在
 * **没有环境变量**的测试环境里会直接抛错（createBrowserClient 要求 URL +
 * key）。解析器本身零依赖，拆出去才能被单测直接钉住，而不必给测试造一整套
 * supabase 桩。见 `sseParser.ts` 的模块注释。
 */
export { SseParser };
export type { AgentStreamFrame };

/**
 * 流式调用失败时抛出的错误。
 *
 * 形状刻意与 axios 错误**兼容**（`response.status` / `response.data.message`）：
 * 前端的错误文案函数（`describeError`）只认这一种形状，若流式路径自造一套，
 * 同一类故障在两条路径下会给出不同文案（甚至一个弹提示一个不弹）。
 */
export class AgentStreamError extends Error {
  /** HTTP 状态码 */
  readonly status: number;
  /** 与 axios 错误同构的响应字段（供 describeError 统一取文案） */
  readonly response: {
    status: number;
    data: { message?: string; error_code?: number };
  };
  /** 后端错误信封里的业务错误码（若响应体是 JSON 信封） */
  readonly errorCode?: number;
  /** 响应体是不是后端的 JSON 错误信封（用来区分「业务 404」与「端点不存在」） */
  readonly hasEnvelope: boolean;

  constructor(
    status: number,
    message: string,
    errorCode?: number,
    hasEnvelope = false
  ) {
    super(message);
    this.name = "AgentStreamError";
    this.status = status;
    this.response = {
      status,
      data: { message, error_code: errorCode }
    };
    this.errorCode = errorCode;
    this.hasEnvelope = hasEnvelope;
  }
}

/** 5xx 的对外文案：与 axios 拦截器同一条口径，绝不透传后端异常细节 */
const SERVER_ERROR_TEXT = "服务暂时不可用，请稍后重试";

/**
 * 流式总时长上限（毫秒）。
 *
 * 取 200s，与 axios 路径的 `CHAT_TIMEOUT` 同值：后端最坏路径是
 * 「决策 60s → 退避 → 重试 60s → 叙事 60s」≈180s+，短于它会误杀慢路径。
 * 超时**只断开浏览器连接**，不会让后端停手——故调用方收到超时后还要补一次
 * 取消（与 axios 路径同一纪律，见 `useAgentChat` 的 isTimeout 分支）。
 */
const STREAM_TIMEOUT = 200000;

/**
 * 读取错误响应体：能解析成后端信封就带出 error_code 与 message。
 *
 * 5xx 一律**替换**成固定文案：axios 拦截器有这条纪律（某些视图自建的 5xx
 * message 会拼 `str(e)`，实测泄漏过 SQL 全文与绑定参数）。流式路径不走拦截器，
 * 纪律必须在这里补上，否则同一个泄漏在流式路径上重现。
 */
async function readErrorEnvelope(
  resp: Response
): Promise<{ message?: string; errorCode?: number; hasEnvelope: boolean }> {
  let text = "";
  try {
    text = await resp.text();
  } catch {
    /* 响应体读不到（已断流）——按「无信封」处理 */
  }
  try {
    const payload = JSON.parse(text) as {
      message?: string;
      error_code?: number;
    };
    if (payload && typeof payload === "object") {
      const message = resp.status >= 500 ? SERVER_ERROR_TEXT : payload.message;
      return {
        message,
        errorCode: payload.error_code,
        hasEnvelope: true
      };
    }
  } catch {
    /* 不是 JSON——多半是框架的 HTML 404 页（端点不存在） */
  }
  return {
    message: resp.status >= 500 ? SERVER_ERROR_TEXT : undefined,
    hasEnvelope: false
  };
}

/**
 * 401 的副作用：登录过期 → 提示 + 强制登出（与 axios 拦截器同款）。
 *
 * 为什么流式路径要自己做：fetch 不经过 axios 拦截器，那套副作用不会自动发生。
 * 不做的话，用户在 token 过期后会看到一条「空错误」——因为 `describeError` 对
 * 401/403 返回空串（不弹气泡），于是**屏幕上什么都不出**，像卡住了。
 */
async function handleUnauthorized(): Promise<void> {
  // 演示身份下没有 Supabase 会话，401 不是「token 过期」——强制登出会把演示
  // 用户踢回登录页（与 axios 拦截器同一类误判）。演示态的 401 只需让上层
  // 抛错展示，不清理会话。
  if (getActiveDemoUserId()) return;
  const { message } = await import("@/utils/message");
  message("登录已过期，请重新登录", { type: "warning" });
  // 延迟导入，避免与 store 产生循环依赖（同 utils/http/index.ts）
  void import("@/store/modules/user").then(({ useUserStoreHook }) => {
    useUserStoreHook().forceLogout();
  });
}

/** 流式请求的回调（按事件分派） */
export type AgentStreamHandlers = {
  /** 第一个事件：会话 id（首轮新建时客户端此时才知道） */
  onMeta?: (sessionId: string) => void;
  /** 已定稿的叙事小节（结论块先到） */
  onBlock?: (block: { type: string; text: string }) => void;
  /** 模型思考增量（句级、已过护栏；#3518）——与正文分离，默认折叠展示 */
  onThinking?: (text: string) => void;
  /** 完整的一轮信封（权威结果） */
  onTurn?: (turn: AgentTurn) => void;
  /** 服务端异常（上游 503 等） */
  onError?: (payload: { message: string; error_code?: number }) => void;
};

/**
 * 流式对话（POST /api/agent/chat/stream/）。
 *
 * 鉴权与 axios 路径同源：Supabase 会话 token → `formatToken` → `Authorization`
 * 头。**不经过 axios 拦截器**，故 401 的「登录过期 + 强制登出」那套副作用在
 * 这里没有——由本模块自己补（见 `handleUnauthorized`）。
 *
 * 超时：axios 路径有 200s 超时（后端最坏路径 ≈180s+），fetch 没有。流式路径
 * 自己兜一个**总时长**上限（`STREAM_TIMEOUT`），否则后端卡住时页面会永远转圈。
 * 超时抛 `AgentStreamError(408)`——与「用户主动停止」（AbortError）区分开：
 * 前者要提示用户，后者必须静默（停止不留痕，见 #1714 验收 1）。
 *
 * @param payload 请求体（与 `POST /api/agent/chat/` 同构）
 * @param handlers 事件回调
 * @param signal 取消信号（停止按钮 abort）
 */
export async function agentChatStream(
  payload: Record<string, unknown>,
  handlers: AgentStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const { data } = await supabase.auth.getSession();
  const accessToken = data.session?.access_token;
  // 身份头必须与 axios 拦截器同源（utils/http/index.ts:80-85）：演示身份下带
  // X-User-Id，且**优先于** Authorization。后端 development 下 X-User-Id 优先于
  // JWT（core/auth.py 的 _resolve_user），流式路径此前只带 token，导致提问落进
  // 真实用户、历史栏按演示用户查——会话看起来「没存下来」。两条路径不能分叉。
  const demoId = getActiveDemoUserId();
  // 内部控制器：把「外部 abort」与「超时 abort」合成一个信号传给 fetch
  const controller = new AbortController();
  const onExternalAbort = (): void => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", onExternalAbort, { once: true });
  }
  const resp = await fetch("/api/agent/chat/stream/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      ...(demoId
        ? { "X-User-Id": demoId }
        : accessToken
          ? { Authorization: formatToken(accessToken) }
          : {})
    },
    body: JSON.stringify(payload),
    signal: controller.signal
  });
  if (!resp.ok) {
    // 401：登录过期 → 与 axios 拦截器同款的提示 + 强制登出（fetch 不走拦截器）
    if (resp.status === 401) {
      await handleUnauthorized();
    }
    // 错误信封是 JSON（{data, message, error_code}）：读出来才知道是「业务 404」
    // 还是「端点不存在」（后者要回落非流式端点）。
    const envelope = await readErrorEnvelope(resp);
    throw new AgentStreamError(
      resp.status,
      envelope.message || `流式对话失败（HTTP ${resp.status}）`,
      envelope.errorCode,
      envelope.hasEnvelope
    );
  }
  if (!resp.body) {
    throw new AgentStreamError(resp.status, "当前浏览器不支持流式响应");
  }
  // #3513：200 但 content-type 不是 event-stream（坏代理把 SSE 换成了 JSON/HTML）
  // 绝不能按 SSE 静默读到底——帧解析出来是空，页面表现为「发了消息永远转圈」。
  // 抛错走 onError 气泡；注意**不进 404/405/501 降级名单**：上游可能已在处理
  // 这条消息，降级重发会造成同一问题问两遍。
  const respType = resp.headers.get("content-type") || "";
  if (!respType.includes("text/event-stream")) {
    throw new AgentStreamError(
      resp.status,
      "服务响应格式异常（非流式），请稍后重试",
      undefined,
      false
    );
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SseParser();
  // 读循环与超时赛跑：超时先到就 abort 掉 fetch，让读循环以 AbortError 结束
  const readLoop = (async () => {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const frames = parser.push(decoder.decode(value, { stream: true }));
      for (const frame of frames) dispatch(frame, handlers);
    }
    for (const frame of parser.flush()) dispatch(frame, handlers);
  })();
  // 读循环的失败必须被吃掉（否则超时胜出后它会变成 unhandled rejection）
  readLoop.catch(() => undefined);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(
        new AgentStreamError(408, "请求超时：精灵思考时间过长，请稍后重试。")
      );
    }, STREAM_TIMEOUT);
  });
  try {
    await Promise.race([readLoop, timeout]);
  } finally {
    if (timer) clearTimeout(timer);
    signal?.removeEventListener("abort", onExternalAbort);
    // 释放读锁：abort 后不释放会让底层连接挂住
    try {
      reader.releaseLock();
    } catch {
      /* 已释放（abort 路径）——忽略 */
    }
  }
}

/** 单帧分发（按 `event` 名分派；未知事件忽略——向前兼容） */
function dispatch(
  frame: AgentStreamFrame,
  handlers: AgentStreamHandlers
): void {
  switch (frame.event) {
    case "meta": {
      const data = frame.data as { session_id?: string };
      if (data?.session_id) handlers.onMeta?.(data.session_id);
      break;
    }
    case "block": {
      const data = frame.data as { type?: string; text?: string };
      if (typeof data?.text === "string") {
        handlers.onBlock?.({ type: data.type ?? "text", text: data.text });
      }
      break;
    }
    case "thinking": {
      const data = frame.data as { text?: string };
      if (typeof data?.text === "string") handlers.onThinking?.(data.text);
      break;
    }
    case "turn": {
      handlers.onTurn?.(frame.data as AgentTurn);
      break;
    }
    case "error": {
      const data = frame.data as { message?: string; error_code?: number };
      handlers.onError?.({
        message: data?.message ?? "服务暂时不可用，请稍后重试",
        error_code: data?.error_code
      });
      break;
    }
    default:
      break;
  }
}
