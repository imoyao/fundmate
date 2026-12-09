/**
 * `agentChatStream` 的「200 但非 event-stream」防御单测（#3513）。
 *
 * 背景：坏代理可能把 SSE 换成 200 + JSON（e2e 万能桩也这个形状）。修复前
 * 客户端按 SSE 读出空帧流后**既不报错也不渲染**——用户发了消息永远转圈。
 * 修复后必须抛 `AgentStreamError`，让 onError 气泡兜底。
 *
 * 为什么能直接测 `agentStream.ts`：模块顶层 import 的 `@/utils/supabase` 与
 * `@/utils/auth` 被 vi.mock 桩掉（注释里说的「无环境变量会抛错」只影响真实
 * 实现，mock 后不会执行），fetch 用 `vi.stubGlobal` 注入假 Response。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@/utils/supabase", () => ({
  supabase: {
    auth: { getSession: vi.fn().mockResolvedValue({ data: { session: null } }) }
  }
}));
vi.mock("@/utils/auth", () => ({ formatToken: (t: string) => `Bearer ${t}` }));

import { agentChatStream, AgentStreamError } from "../agentStream";

/** 造一个最小可读 Response（Node 18+ 的 Response 可直接 new） */
function makeResponse(contentType: string): Response {
  return new Response("not-sse-body", {
    status: 200,
    headers: { "content-type": contentType }
  });
}

describe("agentChatStream：200 但非 SSE 响应（#3513）", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(makeResponse("application/json"))
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("content-type 不是 text/event-stream 时抛 AgentStreamError", async () => {
    const onError = vi.fn();
    await expect(
      agentChatStream({ question: "x" }, { onError })
    ).rejects.toBeInstanceOf(AgentStreamError);
  });

  it("错误信息可读（describeError 直接展示），且不带 hasEnvelope（不进 404/405/501 降级名单）", async () => {
    let caught: unknown;
    try {
      await agentChatStream({ question: "x" }, {});
    } catch (e) {
      caught = e;
    }
    expect(caught).toBeInstanceOf(AgentStreamError);
    const err = caught as AgentStreamError;
    expect(err.message).toContain("非流式");
    expect(err.hasEnvelope).toBe(false);
    // 降级名单只认 404/405/501；200 不在其中 ⇒ 调用方不会重发这条消息
    expect([404, 405, 501]).not.toContain(err.status);
  });

  it("正常 text/event-stream 响应不触发该防御（content-type 守卫不误伤）", async () => {
    const sse =
      'event: turn\ndata: {"role":"assistant","content":"ok","session_id":"s1"}\n\n';
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(sse, {
          status: 200,
          headers: { "content-type": "text/event-stream; charset=utf-8" }
        })
      )
    );
    const onTurn = vi.fn();
    await agentChatStream({ question: "x" }, { onTurn });
    expect(onTurn).toHaveBeenCalledTimes(1);
  });
});
