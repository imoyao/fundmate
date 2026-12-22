/**
 * 账本精灵多会话切换（#3949 / CNB #1937）行为守卫。
 *
 * 钉住四件事：
 * 1. 流式生成中可切换历史会话，不阻塞、不中断原流；
 * 2. 原会话流式回调只写自己的缓存，不污染当前查看会话；
 * 3. 后台完成时标未读/新回答提示，切回后清除；
 * 4. 同会话并发被前端拦截，停止只取消当前会话的 turn。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  agentCancel: vi.fn(),
  agentChat: vi.fn(),
  getAgentSession: vi.fn(),
  listAgentFeedback: vi.fn()
}));
const streamApi = vi.hoisted(() => ({
  agentChatStream: vi.fn()
}));

vi.mock("@/api/agent", () => ({
  agentCancel: api.agentCancel,
  agentChat: api.agentChat,
  getAgentSession: api.getAgentSession,
  listAgentFeedback: api.listAgentFeedback
}));
vi.mock("@/api/agentStream", () => ({
  agentChatStream: streamApi.agentChatStream,
  AgentStreamError: class AgentStreamError extends Error {
    status: number;
    response: { status: number; data: { message: string } };
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
      this.response = { status, data: { message } };
    }
  }
}));

import { useAgentChat } from "../useAgentChat";

type StreamHandlers = {
  onMeta?: (sid: string) => void;
  onBlock?: (b: { type: string; text: string }) => void;
  onTurn?: (turn: {
    type: string;
    content: string;
    session_id: string;
    message_id?: string;
    data?: Record<string, unknown>;
  }) => void;
};

function deferred<T = void>() {
  let resolve!: (v: T | PromiseLike<T>) => void;
  const promise = new Promise<T>(r => {
    resolve = r;
  });
  return { promise, resolve };
}

const detailOf = (
  sid: string,
  turns: Array<{ id: string; user: string; assistant: string }>
) => ({
  data: {
    session_id: sid,
    title: "",
    goal: "",
    turn_count: turns.length,
    created_at: null,
    updated_at: null,
    messages: turns
  }
});

beforeEach(() => {
  api.agentCancel.mockReset().mockResolvedValue({ data: {} });
  api.agentChat.mockReset();
  api.getAgentSession.mockReset();
  api.listAgentFeedback
    .mockReset()
    .mockResolvedValue({ data: { ratings: {} } });
  streamApi.agentChatStream.mockReset();
});

describe("账本精灵多会话切换", () => {
  it("回答中切换历史会话：原流继续写自己的缓存，完成后标未读，切回清除", async () => {
    const chat = useAgentChat();
    const pendingStream = deferred();
    let handlers!: StreamHandlers;
    streamApi.agentChatStream.mockImplementation(
      async (_payload: unknown, h: StreamHandlers) => {
        handlers = h;
        await pendingStream.promise;
      }
    );
    api.getAgentSession.mockImplementation(async (sid: string) => {
      if (sid === "hist-1") {
        return detailOf("hist-1", [
          { id: "m-old", user: "旧问题", assistant: "旧回答" }
        ]);
      }
      return detailOf("sess-new", [
        { id: "srv-2", user: "新问题", assistant: "后台答案" }
      ]);
    });

    chat.input.value = "新问题";
    const sending = chat.send();
    handlers.onMeta?.("sess-new");
    handlers.onBlock?.({ type: "summary", text: "先给结论" });
    expect(chat.pending.value).toBe(true);

    // 流式生成中切到历史会话：不被 pending 拦截
    await chat.switchSession("hist-1");
    expect(chat.currentSessionId.value).toBe("hist-1");
    expect(chat.pending.value).toBe(false);
    expect(chat.messages.value.map(m => m.content)).toEqual([
      "旧问题",
      "旧回答"
    ]);

    // 原会话继续流式并完成：不污染当前查看的 hist-1
    handlers.onBlock?.({ type: "text", text: "补充明细" });
    handlers.onTurn?.({
      type: "result",
      content: "后台答案",
      session_id: "sess-new",
      message_id: "srv-2",
      data: {}
    });
    pendingStream.resolve();
    await sending;

    expect(chat.messages.value.map(m => m.content)).toEqual([
      "旧问题",
      "旧回答"
    ]);
    expect(chat.unreadSessionIds.value).toContain("sess-new");
    expect(chat.unreadNotice.value?.sessionId).toBe("sess-new");

    await chat.switchSession("sess-new");
    expect(chat.unreadSessionIds.value).not.toContain("sess-new");
    expect(chat.unreadNotice.value).toBeNull();
    expect(chat.messages.value.some(m => m.content === "后台答案")).toBe(true);
  });

  it("切回仍在流的原会话直接复用实时缓存，不重新拉详情、不丢在途状态", async () => {
    const chat = useAgentChat();
    const pendingStream = deferred();
    let handlers!: StreamHandlers;
    streamApi.agentChatStream.mockImplementation(
      async (_p: unknown, h: StreamHandlers) => {
        handlers = h;
        await pendingStream.promise;
      }
    );
    api.getAgentSession.mockResolvedValue(
      detailOf("hist-2", [{ id: "m2", user: "旧", assistant: "答" }])
    );
    chat.input.value = "问题";
    const sending = chat.send();
    handlers.onMeta?.("sess-live");
    handlers.onBlock?.({ type: "summary", text: "流式中" });
    await chat.switchSession("hist-2");
    api.getAgentSession.mockClear();

    await chat.switchSession("sess-live");
    expect(api.getAgentSession).not.toHaveBeenCalled();
    expect(chat.pending.value).toBe(true);
    expect(chat.messages.value.map(m => m.content)).toEqual(["问题", ""]);
    expect(chat.messages.value[1]?.blocks?.[0]).toEqual({
      type: "summary",
      text: "流式中"
    });

    handlers.onTurn?.({
      type: "result",
      content: "完成",
      session_id: "sess-live",
      message_id: "srv-live",
      data: {}
    });
    pendingStream.resolve();
    await sending;
    expect(chat.messages.value[1]?.content).toBe("完成");
    expect(chat.unreadSessionIds.value).not.toContain("sess-live");
  });

  it("同会话互斥：已有在途轮次时再次发送被拦；停止按当前 turn_id 取消", async () => {
    const chat = useAgentChat();
    const pendingStream = deferred();
    let handlers!: StreamHandlers;
    streamApi.agentChatStream.mockImplementation(
      async (_p: unknown, h: StreamHandlers) => {
        handlers = h;
        await pendingStream.promise;
      }
    );
    chat.input.value = "第一问";
    const sending = chat.send();
    handlers.onMeta?.("sess-one");
    const payload = streamApi.agentChatStream.mock.calls[0]?.[0] as {
      turn_id?: string;
    };
    expect(payload.turn_id).toBeTruthy();

    chat.input.value = "第二问";
    await chat.send();
    expect(streamApi.agentChatStream).toHaveBeenCalledTimes(1);

    chat.stopPending();
    expect(api.agentCancel).toHaveBeenCalledWith(
      expect.objectContaining({
        turn_id: payload.turn_id,
        session_id: "sess-one"
      })
    );
    pendingStream.resolve();
    await sending;
  });
});
