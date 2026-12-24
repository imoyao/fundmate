/**
 * 账本精灵失败回填守卫（#3859）。
 *
 * 回归形态：发送失败后输入框已被清空、错误气泡只说「请稍后重试」——用户重打整段问题。
 * 判据：
 *   1. send 失败（非主动停止 / 非 preset）把原文回填 input，且不覆盖已有新草稿；
 *   2. describeError 文案给出下一步（问题已保留在输入框 / 账本数据未受影响 / 可直接重发）。
 *
 * 说明：本卡以「失败回填输入框」实现「失败后可直接重发」——输入框已有原文，回车即重发，
 * 比在错误气泡上另放一个「重试」按钮更直接，也避免同一动作双入口 + AgentMessageItem
 * 已 399 行（加按钮会破 400 门禁）。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const chat = read("../useAgentChat.ts");
const format = read("../agentChatFormat.ts");

describe("账本精灵失败回填（#3859）", () => {
  it("send 失败把原文回填输入框（非 preset、且输入框为空时）", () => {
    expect(chat).toContain("if (!preset && !input.value) input.value = text;");
  });

  it("describeError 文案给出下一步（保留在输入框 / 可直接重发）", () => {
    expect(format).toContain("问题已保留在输入框");
    expect(format).toContain("账本数据未受影响");
    expect(format).toContain("可直接重发");
  });
});
