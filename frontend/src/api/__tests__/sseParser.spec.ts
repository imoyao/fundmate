/**
 * 流式 SSE 解析器单测（D144）。
 *
 * 盯三件最容易出错的事：
 * 1. **分片**：TCP 分片与「一帧」没有对应关系——一帧被切成多块、多帧挤在一块，
 *    两种都得能还原（解析器是有状态的，纯函数做不到）；
 * 2. **注释帧**：服务端发 `: keepalive` 保活，按 SSE 规范必须被忽略
 *    （漏处理就会把心跳当成一条消息渲染出来）；
 * 3. **脏数据**：非法 JSON 不能让整条流崩掉（跳过即可）。
 *
 * 为什么直接测 `sseParser.ts` 而不是 `agentStream.ts`：后者顶层 import supabase，
 * 在没有环境变量的测试环境里会直接抛错（createBrowserClient 要求 URL + key）。
 * 解析器本身零依赖，拆出来才能被这样直接钉住。
 */
import { describe, it, expect } from "vitest";
import { SseParser } from "../sseParser";

describe("SseParser", () => {
  it("解析完整的一帧（event + data）", () => {
    const parser = new SseParser();
    const frames = parser.push('event: meta\ndata: {"session_id":"abc"}\n\n');
    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("meta");
    expect(frames[0].data).toEqual({ session_id: "abc" });
  });

  it("一帧被切成多块时，凑齐才产出", () => {
    const parser = new SseParser();
    expect(parser.push("event: block\n")).toHaveLength(0);
    expect(parser.push('data: {"type":"summary"')).toHaveLength(0);
    const frames = parser.push(',"text":"结论"}\n\n');
    expect(frames).toHaveLength(1);
    expect(frames[0].data).toEqual({ type: "summary", text: "结论" });
  });

  it("多帧挤在一块时逐帧产出", () => {
    const parser = new SseParser();
    const frames = parser.push(
      'event: meta\ndata: {"session_id":"s1"}\n\nevent: turn\ndata: {"type":"result"}\n\n'
    );
    expect(frames.map(f => f.event)).toEqual(["meta", "turn"]);
  });

  it("忽略注释帧（keepalive 保活）", () => {
    const parser = new SseParser();
    expect(parser.push(": keepalive\n\n")).toHaveLength(0);
    // 注释帧夹在两个事件帧之间也不能影响解析
    const frames = parser.push(
      'event: meta\ndata: {"session_id":"s1"}\n\n: keepalive\n\nevent: turn\ndata: {}\n\n'
    );
    expect(frames.map(f => f.event)).toEqual(["meta", "turn"]);
  });

  it("非法 JSON 的帧被跳过，不影响后续帧", () => {
    const parser = new SseParser();
    const frames = parser.push(
      'event: block\ndata: {not json}\n\nevent: turn\ndata: {"type":"result"}\n\n'
    );
    expect(frames.map(f => f.event)).toEqual(["turn"]);
  });

  it("没有 event 名的帧被忽略（只有 data 不成帧）", () => {
    const parser = new SseParser();
    expect(parser.push('data: {"x":1}\n\n')).toHaveLength(0);
  });

  it("flush 冲出服务端没以空行收尾的残留帧", () => {
    const parser = new SseParser();
    expect(parser.push('event: turn\ndata: {"type":"result"}')).toHaveLength(0);
    const frames = parser.flush();
    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("turn");
  });

  it("flush 在没有残留时返回空数组", () => {
    const parser = new SseParser();
    expect(parser.flush()).toHaveLength(0);
  });

  it("多行 data 按 SSE 规范用换行连接", () => {
    const parser = new SseParser();
    const frames = parser.push('event: block\ndata: {"a":1,\ndata: "b":2}\n\n');
    expect(frames).toHaveLength(1);
    expect(frames[0].data).toEqual({ a: 1, b: 2 });
  });
});
