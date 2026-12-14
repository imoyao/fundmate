/**
 * `thinking` 事件的分发（#3518）。
 *
 * 三条判据：
 * 1. 思考增量进 `onThinking`，**不**进 `onBlock`——混进去就会被当正文渲染，
 *    答案里凭空多出模型的推理过程；
 * 2. 顺序保持（句级增量按到达顺序回调），否则思考面板的文字会前后错乱；
 * 3. 缺字段的帧静默跳过（服务端演进时的向前兼容，别让一帧坏数据打断整轮）。
 *
 * 与 `agentStreamNonSse.spec.ts` 同样的桩法：supabase / auth 被 mock，
 * fetch 用 `vi.stubGlobal` 注入假 Response。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@/utils/supabase", () => ({
  supabase: {
    auth: { getSession: vi.fn().mockResolvedValue({ data: { session: null } }) }
  }
}));
vi.mock("@/utils/auth", () => ({ formatToken: (t: string) => `Bearer ${t}` }));

import { agentChatStream } from "../agentStream";

function stubSse(body: string): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(body, {
        status: 200,
        headers: { "content-type": "text/event-stream; charset=utf-8" }
      })
    )
  );
}

describe("agentChatStream：thinking 事件（#3518）", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("思考增量进 onThinking、不进 onBlock，且顺序与到达一致", async () => {
    stubSse(
      [
        'event: thinking\ndata: {"type":"thinking","text":"先看持仓。"}\n\n',
        'event: thinking\ndata: {"type":"thinking","text":"再算合计。"}\n\n',
        'event: block\ndata: {"type":"summary","text":"结论"}\n\n',
        'event: turn\ndata: {"type":"result","content":"答案","session_id":"s1"}\n\n'
      ].join("")
    );
    const onThinking = vi.fn();
    const onBlock = vi.fn();
    const onTurn = vi.fn();

    await agentChatStream({}, { onThinking, onBlock, onTurn });

    expect(onThinking.mock.calls.map(c => c[0])).toEqual([
      "先看持仓。",
      "再算合计。"
    ]);
    expect(onBlock).toHaveBeenCalledTimes(1);
    expect(onBlock.mock.calls[0][0]).toEqual({ type: "summary", text: "结论" });
    expect(onTurn).toHaveBeenCalledTimes(1);
  });

  it("缺 text 的 thinking 帧被跳过，不影响后续事件", async () => {
    stubSse(
      [
        'event: thinking\ndata: {"type":"thinking"}\n\n',
        'event: thinking\ndata: {"type":"thinking","text":"有内容"}\n\n',
        'event: turn\ndata: {"type":"result","content":"答案","session_id":"s1"}\n\n'
      ].join("")
    );
    const onThinking = vi.fn();
    const onTurn = vi.fn();

    await agentChatStream({}, { onThinking, onTurn });

    expect(onThinking).toHaveBeenCalledTimes(1);
    expect(onThinking).toHaveBeenCalledWith("有内容");
    expect(onTurn).toHaveBeenCalledTimes(1);
  });
});
