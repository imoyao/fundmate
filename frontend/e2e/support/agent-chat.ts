/**
 * 账本精灵对话链路的共用桩。
 *
 * ## 为什么要有这个文件（2026-12-13，源 #3513 收尾）
 *
 * 对话有**两条端点**：
 *
 * - 主路径 `POST /api/agent/chat/stream/`（块级 SSE，裸 `fetch`，见 `api/agentStream.ts`）
 * - 降级路径 `POST /api/agent/chat/`（axios，`api/agent.ts`）
 *
 * 降级**只在 404 / 405 / 501** 时触发（`views/agent/useAgentChat.ts` 的 `runTurn`）。
 * e2e 不带后端，`vite.config.ts` 的 `/api` 代理拿不到 `127.0.0.1:8000`，回的是 **5xx**
 * ⇒ 前端**不会**回落 ⇒ 页面只出一条错误气泡。于是「只桩了 `/chat/`」的 spec
 * 无论桩多少轮对话都渲染不出来（实测 agent-chat / agent-capabilities 就红在这里）。
 *
 * 两种桩法各有各的用处，本文件把两条都收成一个入口，避免各 spec 再各写一遍：
 *
 * - 默认（`fallback` 缺省 false）：流式端点回 **SSE 帧** `meta → block* → turn`，
 *   走真实主路径。注意 `route.fulfill` 是**一次性**把整个 body 交出去（不是分片流），
 *   所以它钉的是「帧解析 → 渲染」的映射，不钉「边收边渲」的时序。
 * - `fallback: true`：流式端点回 **404**（无信封，等价「后端还没这版端点」），
 *   由前端回落到非流式端点。这条降级链路本身是产品契约，要留覆盖。
 *
 * ## `turns` 传的是「一轮信封的 data」，不是完整信封
 *
 * 两个端点回的东西不同形：非流式是 `{ data, message }` 信封，SSE 的 `turn` 帧里
 * 直接就是那个 `data`。所以这里统一收 `data`，两种形态由本模块各自拼——传整信封
 * 会变成「非流式多包一层 data」（静默错，断言照样看得见但页面渲染不出预期内容）。
 *
 * ## 为什么同时导出 `handle()` 和 `install()`
 *
 * `agent-ask-entry.spec.ts` 把所有 `/api` 收在**一个** catch-all handler 里，原因是
 * 多 route 并存时后注册者优先、窄路由会被 catch-all 穿透（本机实测过：JSON 被当
 * `<script>` 执行 ⇒ pageerror 连坐）。那种 spec 需要「我是否处理了这个请求」的返回
 * 值，而不是自己注册路由。故 `handle(route)` 返回 boolean，`install(page)` 只是把它
 * 注册成两条窄路由的便捷写法。
 */

import type { Page, Route } from "@playwright/test";
import { API_ROUTE } from "./api-route";

/** SSE 主路径：`POST /api/agent/chat/stream/` */
export const AGENT_STREAM_ROUTE = new RegExp(
  API_ROUTE.source + "agent/chat/stream/$"
);

/** 降级路径：`POST /api/agent/chat/` */
export const AGENT_CHAT_ROUTE = new RegExp(API_ROUTE.source + "agent/chat/$");

/** 一轮信封的 `data`（与 `POST /api/agent/chat/` 响应的 `data` 同构） */
export type AgentTurnData = Record<string, unknown>;

export interface AgentChatStubOptions {
  /** 依次回放的一轮轮信封 data；用尽后走 `overflow` */
  turns: AgentTurnData[];
  /** true = 流式端点回 404，让前端回落非流式端点（覆盖降级链路） */
  fallback?: boolean;
  /** 轮次用尽后的响应（默认 429 轮次闸，与后端 ErrorCode.AGENT_TURN_LIMIT_EXCEEDED 同值） */
  overflow?: { status: number; json: unknown };
  /**
   * true = **第一个**「真正答题」的请求挂起不响应，供 abort 用例（点停止）抓在途状态。
   *
   * 挂起**不消耗轮次**：abort 后用户会再发一轮，那一轮必须还能拿到 `turns[0]`
   * （否则拿到的是 overflow 信封，用例会以「6位基金代码 没出现」这种间接形态红）。
   */
  hangFirst?: boolean;
}

export interface AgentChatStub {
  /** 处理该请求并返回 true；与 agent 无关的请求返回 false（调用方继续自己的分支） */
  handle(route: Route): Promise<boolean>;
  /** 独立注册两条窄路由（无 catch-all 的 spec 用） */
  install(page: Page): Promise<void>;
  /** 已收到的请求体（断言「发出去的是什么」用；降级模式下只记真正答题的那个 POST） */
  readonly payloads: string[];
  /** 已消耗的轮次数（降级模式的流式 404 与挂起请求都不算一轮） */
  readonly calls: number;
}

/** 轮次闸实出信封（`ErrorCode.AGENT_TURN_LIMIT_EXCEEDED = (4001, 429)`） */
const DEFAULT_OVERFLOW = {
  status: 429,
  json: { data: null, message: "已超出分析轮次", error_code: 4001 }
};

/** 一帧 SSE 文本（帧边界是空行，见 `api/sseParser.ts`） */
function sseFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

/**
 * 一轮 data → SSE 帧序列。
 *
 * 顺序照后端契约：`meta`（会话 id）→ `block`（结论块先到，D144 的收益所在）→
 * `turn`（权威结果，前端会用它**整条替换**上面推出来的中间态）。`blocks` 缺省时
 * 只发 `meta` + `turn`，渲染结果与走非流式端点时一致。
 */
function sseBody(turn: AgentTurnData): string {
  const frames: string[] = [];
  const sessionId = turn.session_id;
  if (typeof sessionId === "string") {
    frames.push(sseFrame("meta", { session_id: sessionId }));
  }
  const blocks = Array.isArray(turn.blocks) ? turn.blocks : [];
  for (const block of blocks) {
    const { type, text } = (block ?? {}) as { type?: string; text?: string };
    if (typeof text === "string") {
      frames.push(sseFrame("block", { type: type ?? "text", text }));
    }
  }
  frames.push(sseFrame("turn", turn));
  return frames.join("");
}

export function createAgentChatStub(
  options: AgentChatStubOptions
): AgentChatStub {
  const { turns, fallback = false, hangFirst = false } = options;
  const overflow = options.overflow ?? DEFAULT_OVERFLOW;
  const payloads: string[] = [];
  let calls = 0;
  let hung = false;

  /** 取下一轮；用尽则给 overflow（不推进游标，重复请求的结论稳定） */
  function takeTurn(): { turn: AgentTurnData } | { overflow: true } {
    const index = calls++;
    const turn = turns[index];
    return turn ? { turn } : { overflow: true };
  }

  async function handle(route: Route): Promise<boolean> {
    const url = route.request().url();
    const isStream = AGENT_STREAM_ROUTE.test(url);
    if (!isStream && !AGENT_CHAT_ROUTE.test(url)) return false;

    if (isStream) {
      // 降级模式：回「端点不存在」，且**不消耗轮次**——这一轮是交给非流式端点答的。
      // 载荷也不在这里记：一次「答题」在降级模式下是两个请求（先 404 再 POST），
      // 都记就会让「发出去几轮」变成双倍（agent-ask-entry 的 toHaveLength(1) 抓的正是这个）。
      if (fallback) {
        await route.fulfill({
          status: 404,
          contentType: "text/html",
          body: "<!doctype html><title>Not Found</title>"
        });
        return true;
      }
      payloads.push(route.request().postData() ?? "");
      if (hangFirst && !hung) {
        hung = true;
        return true;
      }
      const slot = takeTurn();
      if ("overflow" in slot) {
        await route.fulfill({
          status: overflow.status,
          json: overflow.json as never
        });
        return true;
      }
      await route.fulfill({
        status: 200,
        headers: {
          "content-type": "text/event-stream",
          "cache-control": "no-store"
        },
        body: sseBody(slot.turn)
      });
      return true;
    }

    // 主路径模式下**不桩**降级端点：它真被调到，说明前端回落到了不该回落的地方
    // （或上面把状态码桩错了）。让请求真打出去——红得清楚，别静默兜住把结论洗绿。
    if (!fallback) return false;

    payloads.push(route.request().postData() ?? "");
    if (hangFirst && !hung) {
      hung = true;
      return true;
    }
    const slot = takeTurn();
    if ("overflow" in slot) {
      await route.fulfill({
        status: overflow.status,
        json: overflow.json as never
      });
      return true;
    }
    // 非流式端点回的是完整信封，不是裸 data（见模块注释）
    await route.fulfill({ json: { data: slot.turn, message: "ok" } });
    return true;
  }

  async function install(page: Page): Promise<void> {
    const wire = (route: Route): void => {
      void (async () => {
        if (!(await handle(route))) await route.fallback();
      })();
    };
    await page.route(AGENT_STREAM_ROUTE, wire);
    await page.route(AGENT_CHAT_ROUTE, wire);
  }

  return {
    handle,
    install,
    payloads,
    get calls() {
      return calls;
    }
  };
}

/** 便捷写法：`install` 的一行版 */
export function stubAgentChat(
  page: Page,
  options: AgentChatStubOptions
): Promise<void> {
  return createAgentChatStub(options).install(page);
}
