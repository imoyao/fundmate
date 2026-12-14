/**
 * 流式提问的**身份头**必须与 axios 拦截器同源（utils/http/index.ts）。
 *
 * 回归背景：历史栏走 axios 带 `X-User-Id: 5`（演示用户），流式提问的 fetch
 * 只带 `Authorization`（真实用户的 token）。后端 development 下 X-User-Id
 * 优先于 JWT，于是提问落进 user 1、历史查 user 5——用户看到「对话没存下来」。
 * 库证：agent_session 里 user 5 零条，全都落在真实用户。
 *
 * 三条判据：
 * 1. 演示身份激活 → 带 X-User-Id，且**不带** Authorization（两侧同源，
 *    避免 token 与旁路指向不同人时以谁为准的歧义）；
 * 2. 非演示且有 token → 只带 Authorization（真实用户照旧）；
 * 3. 演示态 401 → 不触发强制登出（演示没有 Supabase 会话，401 不等于过期）。
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

const getActiveDemoUserId = vi.fn<() => string>(() => "");

vi.mock("@/utils/demoMode", () => ({
  getActiveDemoUserId: () => getActiveDemoUserId()
}));

const getSession = vi.fn().mockResolvedValue({
  data: { session: { access_token: "real-token" } }
});
const forceLogout = vi.fn();
vi.mock("@/utils/supabase", () => ({
  supabase: { auth: { getSession: () => getSession() } }
}));
vi.mock("@/utils/auth", () => ({ formatToken: (t: string) => `Bearer ${t}` }));
vi.mock("@/utils/message", () => ({ message: vi.fn() }));
vi.mock("@/store/modules/user", () => ({
  useUserStoreHook: () => ({ forceLogout })
}));

import { agentChatStream } from "../agentStream";

function stubSse(status = 200): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response("event: turn\ndata: {}\n\n", {
        status,
        headers: { "content-type": "text/event-stream" }
      })
    )
  );
}

function lastHeaders(): HeadersInit {
  const fetchMock = vi.mocked(globalThis.fetch);
  return fetchMock.mock.calls[0][1]?.headers as HeadersInit;
}

describe("agentChatStream：身份头与 axios 同源", () => {
  beforeEach(() => {
    getActiveDemoUserId.mockReturnValue("");
    getSession.mockResolvedValue({
      data: { session: { access_token: "real-token" } }
    });
    forceLogout.mockClear();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("演示身份：带 X-User-Id，不带 Authorization", async () => {
    getActiveDemoUserId.mockReturnValue("5");
    stubSse();
    await agentChatStream({}, {});
    expect(lastHeaders()).toMatchObject({ "X-User-Id": "5" });
    expect(lastHeaders()).not.toHaveProperty("Authorization");
  });

  it("真实用户：只带 Authorization，不带 X-User-Id", async () => {
    stubSse();
    await agentChatStream({}, {});
    expect(lastHeaders()).toMatchObject({ Authorization: "Bearer real-token" });
    expect(lastHeaders()).not.toHaveProperty("X-User-Id");
  });

  it("演示态 401 不强制登出（401 仍照常抛错给上层展示）", async () => {
    getActiveDemoUserId.mockReturnValue("5");
    stubSse(401);
    await expect(agentChatStream({}, {})).rejects.toThrow();
    expect(forceLogout).not.toHaveBeenCalled();
  });

  it("真实用户 401 仍强制登出（不能为了演示把生产行为一起改掉）", async () => {
    stubSse(401);
    await expect(agentChatStream({}, {})).rejects.toThrow();
    await vi.waitFor(() => expect(forceLogout).toHaveBeenCalled());
  });
});
