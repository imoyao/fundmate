import { describe, expect, it } from "vitest";
import {
  applyFeedbackRatings,
  cellClass,
  describeError,
  formatCell,
  isCancelled,
  isScalarRecord,
  isTimeout,
  messageToCopyText,
  roleLabel,
  sanitizeBlocks,
  sanitizeProvenance,
  stripEmoji,
  toStreamBlock,
  traceParamsText,
  traceRowSummary,
  turnToMessage,
  usageNoteText
} from "../agentChatFormat";
import type {
  AgentBlock,
  AgentProvenance,
  AgentTraceRow,
  AgentTurn
} from "@/api/agent";
import type { ChatMessage } from "../agentChatFormat";

describe("stripEmoji", () => {
  it("剔除 emoji 但保留正文", () => {
    expect(stripEmoji("净值 📈 上涨 1.2%")).toBe("净值  上涨 1.2%");
  });

  it("连 ZWJ / 变体选择符这类组合残留一并清掉", () => {
    // 家庭 emoji 由 ZWJ 拼接，只删主体会留下不可见的连接符（这里用转义写死，避免编辑期被规范化）
    expect(
      stripEmoji("组合 \u{1F468}\u200D\u{1F469}\u200D\u{1F467} 结束")
    ).not.toMatch(/\u200D/);
  });

  it("纯文本原样返回（中文 / 数字 / 标点）", () => {
    expect(stripEmoji("持仓成本 15200.00 元，浮亏 8.4%。")).toBe(
      "持仓成本 15200.00 元，浮亏 8.4%。"
    );
  });
});

describe("sanitizeBlocks", () => {
  const blocks: AgentBlock[] = [
    { type: "summary", text: "结论 🎯 一句话" },
    { type: "risk", text: "风险 ⚠️ 提示" },
    {
      type: "table",
      columns: [
        { key: "name", label: "名称", kind: "plain" },
        { key: "pnl", label: "盈亏", kind: "pnl" }
      ],
      rows: [
        { name: "某某混合A 🚀", pnl: 1200 },
        { name: "某某债券C", pnl: -300 }
      ],
      truncated: true
    }
  ];

  it("文本块的 emoji 被剔除", () => {
    const out = sanitizeBlocks(blocks) as Array<{ text?: string }>;
    expect(out[0].text).toBe("结论  一句话");
    expect(out[1].text).toBe("风险  提示");
  });

  it("表格只洗字符串单元格，数值原样保留", () => {
    const table = sanitizeBlocks(blocks)[2];
    expect(table.type).toBe("table");
    if (table.type !== "table") throw new Error("unreachable");
    expect(table.rows[0]).toEqual({ name: "某某混合A ", pnl: 1200 });
    expect(table.rows[1]).toEqual({ name: "某某债券C", pnl: -300 });
  });

  it("不修改入参（纯函数，避免响应式对象被就地改写）", () => {
    const before = JSON.stringify(blocks);
    sanitizeBlocks(blocks);
    expect(JSON.stringify(blocks)).toBe(before);
  });

  it("空数组返回空数组", () => {
    expect(sanitizeBlocks([])).toEqual([]);
  });
});

describe("roleLabel", () => {
  it("用户消息不署名（气泡靠右已足够表达）", () => {
    expect(roleLabel("user")).toBe("");
  });

  it("错误态说人话叫「服务提示」", () => {
    expect(roleLabel("error")).toBe("服务提示");
  });

  it("助手消息署名「账本精灵」", () => {
    expect(roleLabel("assistant")).toBe("账本精灵");
  });
});

describe("isScalarRecord", () => {
  it("扁平标量记录可渲染成指标 chips", () => {
    expect(isScalarRecord({ a: "1", b: 2, c: true, d: null })).toBe(true);
  });

  it("空对象也算（Object.values([]).every → true）", () => {
    expect(isScalarRecord({})).toBe(true);
  });

  it("嵌套对象 / 数组 / null 一律不渲染（避免渲染出 [object Object]）", () => {
    expect(isScalarRecord({ a: { b: 1 } })).toBe(false);
    expect(isScalarRecord({ a: [1, 2] })).toBe(false);
    expect(isScalarRecord(null)).toBe(false);
    expect(isScalarRecord("string")).toBe(false);
  });
});

describe("formatCell", () => {
  it("空值统一 —（null / undefined / 空串三个入口）", () => {
    expect(formatCell(null)).toBe("—");
    expect(formatCell(undefined)).toBe("—");
    expect(formatCell("")).toBe("—");
  });

  it("数值千分位 2 位小数", () => {
    expect(formatCell(1234.5)).toBe("1,234.50");
    expect(formatCell(-300)).toBe("-300.00");
  });

  it("字符串原样，布尔值转字符串", () => {
    expect(formatCell("某某混合A")).toBe("某某混合A");
    expect(formatCell(true)).toBe("true");
  });
});

describe("messageToCopyText", () => {
  const structured: ChatMessage = {
    id: "m-copy",
    role: "assistant",
    content:
      "【结论】组合整体盈利。【明细】持仓盈亏如下。【风险提示】市场波动可能使收益回撤。",
    blocks: [
      { type: "summary", text: "组合整体盈利。" },
      { type: "text", text: "持仓盈亏如下。" },
      {
        type: "table",
        columns: [
          { key: "name", label: "名称", kind: "plain" },
          { key: "pnl", label: "盈亏", kind: "pnl" }
        ],
        rows: [
          { name: "赚的基金", pnl: 1000.5 },
          { name: "亏的股票", pnl: -200.25 },
          { name: "", pnl: null }
        ],
        truncated: true
      },
      { type: "risk", text: "市场波动可能使收益回撤。" }
    ],
    data: { total: 12000, rate: "54.63%" },
    thinking: "内部推算过程，不该进剪贴板"
  };

  it("结构化回答：块按序展开，表格按行列、数值用展示格式，指标在上面另起行", () => {
    expect(messageToCopyText(structured)).toBe(
      [
        "组合整体盈利。",
        "持仓盈亏如下。",
        "名称\t盈亏",
        "赚的基金\t1,000.50",
        "亏的股票\t-200.25",
        "—\t—",
        "仅展示前 50 行",
        "市场波动可能使收益回撤。",
        "total: 12000",
        "rate: 54.63%"
      ].join("\n")
    );
  });

  it("不复制 thinking，也不回显正文里的契约标记", () => {
    const text = messageToCopyText(structured);
    expect(text).not.toContain("内部推算过程");
    expect(text).not.toContain("【结论】");
  });

  it("user 消息只复制原文（带 id 不影响）", () => {
    expect(
      messageToCopyText({ id: "m-user", role: "user", content: "帮我查净值" })
    ).toBe("帮我查净值");
  });

  it("无块的助手消息：正文 + 指标", () => {
    expect(
      messageToCopyText({
        id: "m-plain",
        role: "assistant",
        content: "当前组合价值 680400.00 元。",
        data: { xirr: "54.63%" }
      })
    ).toBe("当前组合价值 680400.00 元。\nxirr: 54.63%");
  });

  it("空块数组回退正文；非标量 data 不会渲染出 [object Object]", () => {
    expect(
      messageToCopyText({
        id: "m-empty",
        role: "assistant",
        content: "降级文案",
        blocks: [],
        data: { nested: { a: 1 } }
      })
    ).toBe("降级文案");
  });
});

describe("cellClass", () => {
  it("pnl 列正数染涨红、负数染跌绿", () => {
    expect(cellClass(1, "pnl")).toBe("msg__cell--rise");
    expect(cellClass(-1, "pnl")).toBe("msg__cell--fall");
  });

  it("0 / 非数值不染（汇总行与 0 盈亏不该带方向色）", () => {
    expect(cellClass(0, "pnl")).toBe("");
    expect(cellClass("—", "pnl")).toBe("");
    expect(cellClass("", "pnl")).toBe("");
    expect(cellClass(null, "pnl")).toBe("");
  });

  it("非 pnl 列一律不染", () => {
    expect(cellClass(1200, "plain")).toBe("");
    expect(cellClass(-1200, "plain")).toBe("");
  });

  it("数字字符串按数值判断（后端可能把数值序列化）", () => {
    expect(cellClass("1200", "pnl")).toBe("msg__cell--rise");
    expect(cellClass("-1200.5", "pnl")).toBe("msg__cell--fall");
  });
});

describe("describeError", () => {
  it("超时单独说清楚（不是链路坏了，是模型想久了）", () => {
    expect(describeError({ code: "ECONNABORTED" })).toMatch(/请求超时/);
    expect(describeError({ message: "timeout of 120000ms exceeded" })).toMatch(
      /请求超时/
    );
  });

  it("401 / 403 返回空串（全局拦截器已统一提示，不再进气泡）", () => {
    expect(describeError({ response: { status: 401 } })).toBe("");
    expect(describeError({ response: { status: 403 } })).toBe("");
  });

  it("429 优先用后端文案，缺失时给默认文案", () => {
    expect(
      describeError({
        response: { status: 429, data: { message: "已超出分析轮次" } }
      })
    ).toBe("已超出分析轮次");
    expect(describeError({ response: { status: 429 } })).toMatch(/过于频繁/);
  });

  it("503 走「服务繁忙」默认文案，也认后端文案", () => {
    expect(describeError({ response: { status: 503 } })).toMatch(/繁忙/);
    expect(
      describeError({
        response: { status: 503, data: { message: "上游限流" } }
      })
    ).toBe("上游限流");
  });

  it("其余一律「请求失败」兜底", () => {
    // #3859：兜底文案在核心提示后追加了「问题已保留在输入框…可直接重发」，
    // 故断言核心前缀（不再精确绑定尾句），文案后续微调不误红
    expect(describeError({ response: { status: 500 } })).toMatch(
      /^请求失败，请稍后重试。/
    );
    expect(describeError(new Error("boom"))).toMatch(/^请求失败，请稍后重试。/);
    expect(describeError(undefined)).toMatch(/^请求失败，请稍后重试。/);
  });
});

describe("isCancelled", () => {
  it("axios 的 ERR_CANCELED 与 CanceledError 文案都识别", () => {
    expect(isCancelled({ code: "ERR_CANCELED" })).toBe(true);
    expect(isCancelled({ message: "canceled" })).toBe(true);
  });

  it("流式路径的 AbortError 也算取消（点停止不能弹错误气泡）", () => {
    // fetch + ReadableStream 被 abort 时浏览器抛 DOMException，name === "AbortError"，
    // 文案是「The operation was aborted.」（不含 cancel）——漏认就成了错误气泡。
    expect(isCancelled({ name: "AbortError" })).toBe(true);
    expect(
      isCancelled({ name: "AbortError", message: "The operation was aborted." })
    ).toBe(true);
  });

  it("普通错误不算取消（不能被误吞成「静默结束」）", () => {
    expect(isCancelled({ message: "Network Error" })).toBe(false);
    expect(isCancelled(undefined)).toBe(false);
  });
});

describe("isTimeout", () => {
  it("axios 超时（ECONNABORTED / timeout 文案）识别为超时", () => {
    expect(isTimeout({ code: "ECONNABORTED" })).toBe(true);
    expect(isTimeout({ message: "timeout of 200000ms exceeded" })).toBe(true);
  });

  it("流式路径自抛的 408 也算超时（超时分支要补一次取消）", () => {
    expect(isTimeout({ response: { status: 408 } })).toBe(true);
  });

  it("取消与普通错误都不算超时（超时分支要补一次取消，不能误触发）", () => {
    expect(isTimeout({ code: "ERR_CANCELED" })).toBe(false);
    expect(isTimeout({ message: "Network Error" })).toBe(false);
    expect(isTimeout(undefined)).toBe(false);
  });
});

// ── D144：流式与非流式共用同一套渲染口径 ────────────────────────────────

describe("turnToMessage", () => {
  it("result 态：正文 + 指标数据 + 行级表格块", () => {
    const turn: AgentTurn = {
      type: "result",
      content: "您的净资产为 12,000 元。",
      session_id: "s1",
      data: { total_assets_cny: 12000 },
      blocks: [
        { type: "summary", text: "净值小幅上涨" },
        {
          type: "table",
          columns: [{ key: "name", label: "名称", kind: "plain" }],
          rows: [{ name: "某某混合A" }],
          truncated: false
        }
      ]
    };
    const msg = turnToMessage(turn);
    expect(msg.role).toBe("assistant");
    expect(msg.content).toBe("您的净资产为 12,000 元。");
    expect(msg.data).toEqual({ total_assets_cny: 12000 });
    expect(msg.blocks).toHaveLength(2);
  });

  it("error 态：渲染成「服务提示」气泡", () => {
    const msg = turnToMessage({
      type: "error",
      content: "服务暂时不可用",
      session_id: "s1"
    } as AgentTurn);
    expect(msg.role).toBe("error");
    expect(msg.content).toBe("服务暂时不可用");
  });

  it("clarify / cancelled 态：纯文本助手消息", () => {
    for (const type of ["clarify", "cancelled"] as const) {
      const msg = turnToMessage({
        type,
        content: "想看多久的走势？",
        session_id: "s1"
      } as AgentTurn);
      expect(msg.role).toBe("assistant");
      expect(msg.content).toBe("想看多久的走势？");
      expect(msg.blocks).toBeUndefined();
    }
  });

  it("非扁平结构（嵌套 / 数组）不进指标 chips", () => {
    const msg = turnToMessage({
      type: "result",
      content: "正文",
      session_id: "s1",
      data: { nested: { a: 1 } }
    } as AgentTurn);
    expect(msg.data).toBeUndefined();
  });
});

describe("用量元数据（#3759）", () => {
  it("turnToMessage 把 usage / session_tokens / model / latency_ms 带到消息上", () => {
    const msg = turnToMessage({
      type: "result",
      content: "正文",
      session_id: "s1",
      data: {},
      usage: { tokens: 1234, cached: 200 },
      session_tokens: 5678,
      model: "glm-5-2-260617",
      latency_ms: 3210
    } as AgentTurn);
    expect(msg.usage).toEqual({ tokens: 1234, cached: 200 });
    expect(msg.sessionTokens).toBe(5678);
    expect(msg.model).toBe("glm-5-2-260617");
    expect(msg.latencyMs).toBe(3210);
  });

  it("error 态也带元数据（失败轮烧的 token 照样要看得见）", () => {
    const msg = turnToMessage({
      type: "error",
      content: "服务暂时不可用",
      session_id: "s1",
      usage: { tokens: 84, cached: 0 },
      session_tokens: 84
    } as AgentTurn);
    expect(msg.usage).toEqual({ tokens: 84, cached: 0 });
    expect(msg.sessionTokens).toBe(84);
  });

  it("信封没给 usage 时整块缺省（不是 {tokens: 0}）", () => {
    const msg = turnToMessage({
      type: "result",
      content: "正文",
      session_id: "s1",
      data: {}
    } as AgentTurn);
    expect(msg.usage).toBeUndefined();
    expect(msg.sessionTokens).toBeUndefined();
  });

  it("usageNoteText：两档都显示，带千分位", () => {
    expect(usageNoteText({ tokens: 1234, cached: 0 }, 5678)).toBe(
      "本轮 1,234 tokens · 本次会话 5,678 tokens"
    );
  });

  it("usageNoteText：没有会话累计时只显示本轮（不编一个 0 出来）", () => {
    expect(usageNoteText({ tokens: 42, cached: 0 })).toBe("本轮 42 tokens");
  });

  it("usageNoteText：无 usage 返回空串（调用方据此不渲染那一行）", () => {
    expect(usageNoteText(undefined, 5678)).toBe("");
  });

  it("tokens = 0 视同没有数据（上游没回 usage 时不能渲染成「本轮 0 tokens」）", () => {
    expect(usageNoteText({ tokens: 0, cached: 0 }, 5678)).toBe("");
    const msg = turnToMessage({
      type: "result",
      content: "正文",
      session_id: "s1",
      data: {},
      usage: { tokens: 0, cached: 0 },
      session_tokens: 0
    } as AgentTurn);
    expect(msg.usage).toBeUndefined();
  });
});

describe("toStreamBlock", () => {
  it("summary / risk 按原类型保留", () => {
    expect(toStreamBlock({ type: "summary", text: "结论" })).toEqual({
      type: "summary",
      text: "结论"
    });
    expect(toStreamBlock({ type: "risk", text: "有波动风险" })).toEqual({
      type: "risk",
      text: "有波动风险"
    });
  });

  it("text 与未知类型都降级成 text 块（渲染层不认识就当普通段落）", () => {
    expect(toStreamBlock({ type: "text", text: "明细" }).type).toBe("text");
    expect(toStreamBlock({ type: "whatever", text: "明细" }).type).toBe("text");
  });

  it("首尾空白被裁掉（与后端 parse_narrative_blocks 同口径）", () => {
    expect(toStreamBlock({ type: "text", text: "  正文\n" }).text).toBe("正文");
  });

  it("emoji 被剔除（与权威块同一套清洗）", () => {
    // 顺序：先剔 emoji 再 trim，故尾部空格也一并消失（与权威块口径一致）
    expect(toStreamBlock({ type: "summary", text: "结论 🎯" }).text).toBe(
      "结论"
    );
  });
});

describe("turnToMessage 的 #3760 字段（message_id / variants）", () => {
  it("result 态带 message_id → 落到 serverId（重新生成 / 反馈的寻址键）", () => {
    const msg = turnToMessage({
      type: "result",
      content: "答案",
      data: {},
      session_id: "s1",
      message_id: "m-1"
    } as AgentTurn);
    expect(msg.serverId).toBe("m-1");
  });

  it("cancelled 态不带 message_id（那一轮从未发生），信封里即便有也忽略", () => {
    const msg = turnToMessage({
      type: "cancelled",
      content: "已停止分析。",
      session_id: "s1",
      message_id: "m-1"
    } as AgentTurn);
    expect(msg.serverId).toBeUndefined();
  });

  it("variants 逐条 stripEmoji（与正文同一口径）；无 variants 时字段缺省", () => {
    const withVariants = turnToMessage({
      type: "result",
      content: "新答",
      data: {},
      session_id: "s1",
      message_id: "m-1",
      variants: ["旧答 🎯", "更旧的答"]
    } as AgentTurn);
    expect(withVariants.variants).toEqual(["旧答 ", "更旧的答"]);

    const plain = turnToMessage({
      type: "result",
      content: "新答",
      data: {},
      session_id: "s1"
    } as AgentTurn);
    expect(plain.variants).toBeUndefined();
  });
});

describe("applyFeedbackRatings（#3758 读回，2026-12-19）", () => {
  const base = (serverId?: string): ChatMessage => ({
    id: `local-${serverId ?? "x"}`,
    role: "assistant",
    content: "答案",
    serverId
  });

  it("按服务端消息 id 贴上表态（本地渲染 id 不参与匹配）", () => {
    const out = applyFeedbackRatings([base("m-1"), base("m-2")], {
      "m-1": "like"
    });
    expect(out[0].rating).toBe("like");
    expect(out[1].rating).toBeUndefined();
  });

  it("没有 serverId 的消息不贴（读不回就别瞎猜）", () => {
    const out = applyFeedbackRatings([base()], { "local-x": "dislike" });
    expect(out[0].rating).toBeUndefined();
  });

  it("读回为空时原样返回，不给消息塞 undefined 字段", () => {
    const msg = base("m-1");
    const out = applyFeedbackRatings([msg], {});
    expect(out[0]).toBe(msg);
  });
});

describe("sanitizeProvenance", () => {
  const provenance: AgentProvenance = {
    tool_calls: [
      {
        name: "get_fund_profile 🎯",
        params: { code: "005827", token: "***" },
        status: "result"
      }
    ],
    related_funds: ["005827", "12345", "000001"]
  };

  it("工具名剔 emoji，基金代码只留 6 位数字（详情跳转的安全闸）", () => {
    const out = sanitizeProvenance(provenance);
    expect(out?.tool_calls[0].name).toBe("get_fund_profile ");
    expect(out?.related_funds).toEqual(["005827", "000001"]);
  });

  it("老后端不带 provenance 时返回 undefined，组件不渲染面板", () => {
    expect(sanitizeProvenance(undefined)).toBeUndefined();
    expect(
      sanitizeProvenance({ tool_calls: [], related_funds: [] })
    ).toBeUndefined();
  });

  it("turnToMessage 把溯源带进展示消息，且不进复制文本", () => {
    const turn: AgentTurn = {
      type: "result",
      content: "结论",
      data: {},
      provenance,
      session_id: "s1"
    };
    const msg = turnToMessage(turn);
    expect(msg.provenance?.related_funds).toEqual(["005827", "000001"]);
    expect(messageToCopyText({ ...msg, id: "m1" })).not.toContain("005827");
  });
});

describe("历史 trace 展示（D176）", () => {
  const row: AgentTraceRow = {
    id: 1,
    turn: 2,
    intent: "execute_tool",
    tool_name: "get_fund_profile",
    tool_params: { code: "005827", period: "1y", token: "***" },
    latency_ms: 120,
    tokens: 800,
    status: "result",
    blocked: false,
    guard_hits: [],
    created_at: null
  };

  it("一行说清轮次 / 工具 / 耗时 / token", () => {
    expect(traceRowSummary(row)).toBe(
      "第 2 轮 · get_fund_profile · 120ms · 800 tokens"
    );
  });

  it("没有工具名时退回 intent，耗时缺失显示占位", () => {
    expect(traceRowSummary({ ...row, tool_name: null, latency_ms: null })).toBe(
      "第 2 轮 · execute_tool · — · 800 tokens"
    );
  });

  it("参数只露前 3 项（时间轴不是 JSON dump）", () => {
    expect(traceParamsText(row)).toBe("code=005827 · period=1y · token=***");
    expect(traceParamsText({ ...row, tool_params: {} })).toBe("");
  });
});
