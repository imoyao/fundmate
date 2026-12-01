/**
 * SSE 帧解析（纯逻辑，零依赖）。
 *
 * 为什么要独立成文件：解析器本身不需要网络、不需要鉴权，但 `agentStream.ts`
 * 顶层会 import supabase（取 token），那会在**没有环境变量**的测试环境里直接
 * 抛错（createBrowserClient 要求 URL + key）。把解析器拆出来，它就能被单测
 * 直接钉住，而不必给测试造一整套 supabase 桩。
 *
 * 为什么必须有状态：TCP 分片与「一帧」没有对应关系——一帧可能被切成多个 chunk
 * 到达，多个帧也可能挤在一个 chunk 里。解析必须是**增量**的（有缓冲），
 * 纯函数做不到。
 */

/** 解析出的帧（`data` 仍是原始 JSON 文本的解析结果，未按业务类型细分） */
export type AgentStreamFrame = {
  event: string;
  data: unknown;
};

/**
 * 增量 SSE 帧解析器。
 *
 * 用法：
 * ```ts
 * const parser = new SseParser();
 * for await (const chunk of stream) {
 *   for (const frame of parser.push(chunk)) { ... }
 * }
 * ```
 */
export class SseParser {
  /** 尚未凑成完整一帧的残留文本 */
  private buffer = "";

  /**
   * 喂一段增量文本，返回本次能定稿的帧。
   *
   * 帧边界是**空行**（SSE 规范）。注释行（以 `:` 开头）按规范忽略——后端用它
   * 保活（`X-Accel-Buffering` 关掉 Nginx 缓冲后，长时间无输出的连接需要心跳，
   * 否则会被中间代理按空闲超时掐断）。
   */
  push(chunk: string): AgentStreamFrame[] {
    this.buffer += chunk;
    const frames: AgentStreamFrame[] = [];
    // 一帧可能带多行 data（SSE 规范允许），故按空行切、而不是按行切
    let sep = this.buffer.indexOf("\n\n");
    while (sep >= 0) {
      const raw = this.buffer.slice(0, sep);
      this.buffer = this.buffer.slice(sep + 2);
      const frame = parseFrame(raw);
      if (frame) frames.push(frame);
      sep = this.buffer.indexOf("\n\n");
    }
    return frames;
  }

  /** 流结束时冲掉残留（服务端没以空行收尾时的兜底） */
  flush(): AgentStreamFrame[] {
    const raw = this.buffer;
    this.buffer = "";
    const frame = parseFrame(raw);
    return frame ? [frame] : [];
  }
}

/** 一帧原始文本 → 帧对象；注释 / 空帧 / 无 event 名 → null（忽略） */
function parseFrame(raw: string): AgentStreamFrame | null {
  let event = "";
  const dataLines: string[] = [];
  for (const line of raw.split("\n")) {
    if (!line || line.startsWith(":")) continue; // 空行 / 注释（保活帧）
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      // 规范：data 后的一个空格要去掉
      dataLines.push(line.slice("data:".length).replace(/^ /, ""));
    }
  }
  if (!event || !dataLines.length) return null;
  const text = dataLines.join("\n");
  try {
    return { event, data: JSON.parse(text) };
  } catch {
    // 非法 JSON 不该让整条流崩掉（服务端 bug 或代理插入了垃圾）
    return null;
  }
}
