/**
 * 账本精灵的会话编排（#980 拆分产物；#3949 / CNB #1937 多会话切换）。
 *
 * 状态分两层，改动时别混回一层：
 * 1. **展示层**：`currentKey` 指向当前查看的会话缓存，切换只改它，不 abort 任何在途流；
 * 2. **在途轮次**：按会话 key 维护 `turns`（每条会话同一时间最多一轮），
 *    流式回调只写自己所属会话的缓存，绝不写当前展示的 `messages`。
 *
 * 四条不变量：
 * 1. **服务端权威会话（S2）**：`sessionId` 只 ← 后端下发的 `turn.session_id`；
 *    首轮在拿到 `meta` 前用本地 `local:<turnId>` 临时 key，拿到后归档到服务端 id。
 * 2. **停止是两层**（#1714）：abort 管本地体验，`agentCancel` 按本轮 `turn_id` 寻址。
 * 3. **停止不留痕**：abort 后不弹错误气泡，用「已停止本轮分析」反馈。
 * 4. **流式与非流式同体**（D144）：降级路径共用 `turnToMessage`。
 */

import { computed, markRaw, nextTick, reactive, ref, watch } from "vue";
import {
  agentCancel,
  agentChat,
  getAgentSession,
  getAgentTraces,
  listAgentFeedback
} from "@/api/agent";
import { AgentStreamError, agentChatStream } from "@/api/agentStream";
import type { AgentThinkingMode, AgentTraceRow, AgentTurn } from "@/api/agent";
import {
  applyFeedbackRatings,
  describeError,
  isCancelled,
  isTimeout,
  stripEmoji,
  toStreamBlock,
  turnToMessage
} from "./agentChatFormat";
import type { ChatMessage, ChatMessageDraft } from "./agentChatFormat";
import {
  loadDeepThinking,
  modeForDeep,
  saveDeepThinking
} from "./agentThinking";

/** 前端随机 id（#3757 起轮次与消息共用）；非安全上下文回退时间戳 + 随机串。 */
function newClientId(): string {
  const webCrypto = globalThis.crypto as Crypto | undefined;
  if (typeof webCrypto?.randomUUID === "function") {
    return webCrypto.randomUUID();
  }
  return `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function isLocalKey(key: string): boolean {
  return key.startsWith("local:");
}

/** 最近的**可滚动祖先**（#1756）：按计算样式与内容溢出判断，不写死类名。 */
function scrollParentOf(el: HTMLElement): HTMLElement | null {
  let cur = el.parentElement;
  while (cur) {
    const { overflowY } = getComputedStyle(cur);
    if (
      (overflowY === "auto" ||
        overflowY === "scroll" ||
        overflowY === "overlay") &&
      cur.scrollHeight > cur.clientHeight
    ) {
      return cur;
    }
    cur = cur.parentElement;
  }
  return null;
}

type TurnOutcome = "success" | "cancelled" | "error" | null;

type ActiveTurn = {
  turnId: string;
  /** 当前归属会话 key（首轮拿到 meta 后由 local key 迁到服务端 session_id） */
  sessionKey: string;
  sessionId: string | null;
  controller: AbortController;
  stopping: boolean;
  streaming: boolean;
  /** 助手消息在所属会话缓存里的下标；-1 = 还没建 */
  assistantIdx: number;
  thinkingText: string;
  regenerateId?: string;
  targetIdx?: number;
  previous?: ChatMessage;
  preset: boolean;
  originalText: string;
  /** 本轮实际思考档位（默认跟随全局开关；「问这个」入口强制 fast，直接作答） */
  thinking: AgentThinkingMode;
  outcome: TurnOutcome;
};

export function useAgentChat() {
  /** 按会话 key 缓存消息；key = session_id 或首轮未落库时的 local:<turnId> */
  const sessionCache = reactive<Record<string, ChatMessage[]>>({});
  /** 在途轮次：按会话 key 索引（同会话互斥，跨会话可并行） */
  const turns = reactive<Record<string, ActiveTurn>>({});
  /** 当前展示的会话 key；null = 空白新对话 */
  const currentKey = ref<string | null>(null);
  const currentSessionId = computed<string | null>(() => {
    const key = currentKey.value;
    return key && !isLocalKey(key) ? key : null;
  });
  /** 兼容旧调用方的别名：当前展示的服务端会话 id（首轮 meta 前为 null） */
  const sessionId = currentSessionId;
  /** 历史会话的决策时间轴（D176）：只在回放历史时加载，当前对话不发请求 */
  const traceRows = ref<AgentTraceRow[]>([]);

  const messages = computed<ChatMessage[]>(() => {
    const key = currentKey.value;
    return key ? (sessionCache[key] ?? []) : [];
  });

  /** 当前展示会话在跑的那一轮（没有则 null） */
  const currentTurn = computed<ActiveTurn | null>(() => {
    const key = currentKey.value;
    return key ? (turns[key] ?? null) : null;
  });

  const input = ref("");
  const stopping = computed(() => currentTurn.value?.stopping ?? false);
  const streaming = computed(() => currentTurn.value?.streaming ?? false);
  const pending = computed(() => currentTurn.value !== null);
  /** 每个会话的「已停止本轮分析」提示（切走再切回仍保留，直到该会话再发一轮） */
  const stoppedKeys = reactive<Record<string, boolean>>({});
  const stopped = computed(() => {
    const key = currentKey.value;
    return !!key && !!stoppedKeys[key];
  });
  /** 未读/新回答标记：仅在轮次成功完成且用户当前不在该会话时点亮 */
  const unreadMap = reactive<Record<string, boolean>>({});
  /** 切换会话的加载态（与「当前会话是否有在途轮次」的 pending 分离） */
  const sessionLoadingId = ref<string | null>(null);

  const deepThinking = ref<boolean>(loadDeepThinking());
  watch(deepThinking, on => saveDeepThinking(on));
  const thinkingMode = computed(() => modeForDeep(deepThinking.value));
  const historyOpen = ref(false);
  const historyRefreshToken = ref(0);
  const listRef = ref<HTMLElement>();
  const bottomRef = ref<HTMLElement>();
  let switchSeq = 0;

  const sendDisabled = computed(() =>
    pending.value ? stopping.value : input.value.trim().length === 0
  );

  const statusText = computed(() => {
    if (pending.value) {
      if (streaming.value) return "正在生成中，已给出的部分可以先看";
      return currentTurn.value?.thinking === "deep"
        ? "深度思考中：先想再答，首字可能要 20~50 秒"
        : "正在整理分析结果，约 2~5 秒";
    }
    if (stopped.value) return "已停止本轮分析，可直接再问";
    return "";
  });

  /** 有在途轮次的会话 id（历史条目据此禁用删除，避免删掉进行中会话） */
  const busySessionIds = computed<string[]>(() =>
    Object.keys(turns).filter(k => !isLocalKey(k))
  );

  const unreadSessionIds = computed<string[]>(() =>
    Object.keys(unreadMap).filter(id => unreadMap[id])
  );

  const unreadNotice = computed<{ sessionId: string; title: string } | null>(
    () => {
      const sid = unreadSessionIds.value.find(
        id => id !== currentSessionId.value
      );
      if (!sid) return null;
      return { sessionId: sid, title: titleForSession(sid) };
    }
  );

  function titleForSession(sid: string): string {
    const list = sessionCache[sid] ?? [];
    const firstUser = list.find(
      m => m.role === "user" && m.content.trim().length > 0
    );
    const title = firstUser?.content.trim().replace(/\s+/g, " ").slice(0, 20);
    return title || "历史会话";
  }

  function scrollChat(): void {
    void nextTick().then(() => {
      const anchor = bottomRef.value;
      if (!anchor) return;
      const scroller = scrollParentOf(anchor);
      if (scroller) {
        scroller.scrollTop = scroller.scrollHeight;
        return;
      }
      anchor.scrollIntoView({ block: "end" });
    });
  }

  function scrollIfCurrent(key: string): void {
    if (currentKey.value === key) scrollChat();
  }

  function ensureMessages(key: string): ChatMessage[] {
    if (!sessionCache[key]) sessionCache[key] = [];
    return sessionCache[key];
  }

  function pushMessage(key: string, msg: ChatMessageDraft): string {
    const list = ensureMessages(key);
    const id = newClientId();
    list.push({ ...msg, id });
    scrollIfCurrent(key);
    return id;
  }

  function clearUnread(sid: string | null | undefined): void {
    if (sid && unreadMap[sid]) delete unreadMap[sid];
  }

  function forgetSession(sid: string): void {
    delete sessionCache[sid];
    delete unreadMap[sid];
    delete stoppedKeys[sid];
  }

  function cancelTurn(turn: ActiveTurn): void {
    if (!turn.turnId) return;
    const req = {
      turn_id: turn.turnId,
      session_id: turn.sessionId ?? undefined
    };
    agentCancel(req).catch(() => undefined);
  }

  function stopPending(): void {
    const turn = currentTurn.value;
    if (!turn || turn.stopping) return;
    turn.stopping = true;
    stoppedKeys[turn.sessionKey] = true;
    cancelTurn(turn);
    turn.controller.abort();
  }

  /** 首轮拿到服务端 session_id：把缓存与在途轮次从 local key 归档到真实会话 key */
  function bindServerSession(turn: ActiveTurn, sid: string): void {
    if (!sid) return;
    const oldKey = turn.sessionKey;
    if (oldKey !== sid) {
      const oldMessages = sessionCache[oldKey];
      if (oldMessages) {
        if (!sessionCache[sid]) sessionCache[sid] = oldMessages;
        delete sessionCache[oldKey];
      }
      delete turns[oldKey];
      turn.sessionKey = sid;
      turn.sessionId = sid;
      turns[sid] = turn;
      if (stoppedKeys[oldKey]) {
        delete stoppedKeys[oldKey];
        stoppedKeys[sid] = true;
      }
      if (currentKey.value === oldKey) currentKey.value = sid;
    }
    turn.sessionId = sid;
  }

  function writeAssistant(turn: ActiveTurn, msg: ChatMessageDraft): void {
    const list = ensureMessages(turn.sessionKey);
    if (turn.assistantIdx < 0) {
      const id = newClientId();
      list.push({ ...msg, id });
      turn.assistantIdx = list.length - 1;
    } else {
      const previous = list[turn.assistantIdx];
      if (!previous) {
        list.push({ ...msg, id: newClientId() });
        turn.assistantIdx = list.length - 1;
      } else {
        list[turn.assistantIdx] = {
          ...msg,
          id: previous.id,
          ...(previous.rating ? { rating: previous.rating } : {})
        };
      }
    }
    scrollIfCurrent(turn.sessionKey);
  }

  function writeThinking(turn: ActiveTurn, piece: string): void {
    turn.thinkingText += stripEmoji(piece);
    turn.streaming = true;
    if (turn.assistantIdx < 0) {
      writeAssistant(turn, {
        role: "assistant",
        content: "",
        blocks: [],
        thinking: turn.thinkingText
      });
      return;
    }
    const list = ensureMessages(turn.sessionKey);
    const cur = list[turn.assistantIdx];
    if (!cur) return;
    list[turn.assistantIdx] = { ...cur, thinking: turn.thinkingText };
    scrollIfCurrent(turn.sessionKey);
  }

  function restorePrevious(turn: ActiveTurn): void {
    if (turn.targetIdx === undefined || !turn.previous) return;
    const list = ensureMessages(turn.sessionKey);
    list[turn.targetIdx] = turn.previous;
  }

  async function runTurn(
    turn: ActiveTurn,
    text: string
  ): Promise<AgentTurn | null> {
    const payload = {
      message: text,
      session_id: turn.sessionId ?? undefined,
      turn_id: turn.turnId,
      thinking: turn.thinking,
      regenerate_id: turn.regenerateId
    };
    let finalTurn: AgentTurn | null = null;
    try {
      await agentChatStream(
        payload,
        {
          onMeta: sid => {
            bindServerSession(turn, sid);
            historyRefreshToken.value += 1;
          },
          onBlock: block => {
            if (turn.assistantIdx < 0) {
              writeAssistant(turn, {
                role: "assistant",
                content: "",
                blocks: []
              });
            }
            turn.streaming = true;
            const list = ensureMessages(turn.sessionKey);
            const cur = list[turn.assistantIdx];
            if (!cur) return;
            list[turn.assistantIdx] = {
              ...cur,
              blocks: [...(cur.blocks ?? []), toStreamBlock(block)]
            };
            scrollIfCurrent(turn.sessionKey);
          },
          onThinking: piece => {
            writeThinking(turn, piece);
          },
          onTurn: result => {
            bindServerSession(turn, result.session_id);
            finalTurn = result;
            turn.outcome =
              result.type === "cancelled"
                ? "cancelled"
                : result.type === "error"
                  ? "error"
                  : "success";
            if (result.type === "cancelled" && turn.targetIdx !== undefined)
              return;
            const msg = turnToMessage(result);
            if (turn.thinkingText) msg.thinking = turn.thinkingText;
            writeAssistant(turn, msg);
          },
          onError: err => {
            turn.outcome = "error";
            writeAssistant(turn, { role: "error", content: err.message });
          }
        },
        turn.controller.signal
      );
    } catch (e: unknown) {
      const fallBack =
        e instanceof AgentStreamError &&
        turn.assistantIdx < 0 &&
        turn.targetIdx === undefined &&
        [404, 405, 501].includes(e.status);
      if (!fallBack) throw e;
      const res = await agentChat(payload, turn.controller.signal);
      const result: AgentTurn = res.data;
      bindServerSession(turn, result.session_id);
      finalTurn = result;
      turn.outcome =
        result.type === "cancelled"
          ? "cancelled"
          : result.type === "error"
            ? "error"
            : "success";
      if (!(result.type === "cancelled" && turn.targetIdx !== undefined)) {
        writeAssistant(turn, turnToMessage(result));
      }
    }
    return finalTurn;
  }

  /** 收尾：释放会话占用、点亮未读、通知历史栏刷新 */
  function finishTurn(turn: ActiveTurn): void {
    const key = turn.sessionKey;
    if (turns[key] === turn) delete turns[key];
    if (
      turn.outcome === "success" &&
      turn.sessionId &&
      currentKey.value !== key
    ) {
      unreadMap[key] = true;
    }
    historyRefreshToken.value += 1;
  }

  function handleSendError(
    turn: ActiveTurn,
    e: unknown,
    text: string,
    preset: boolean
  ): void {
    if (isCancelled(e)) {
      turn.outcome = "cancelled";
      return;
    }
    if (isTimeout(e)) cancelTurn(turn);
    const sameView = currentKey.value === turn.sessionKey;
    if (
      (e as { response?: { status?: number } })?.response?.status === 404 &&
      sameView
    ) {
      currentKey.value = null;
    }
    turn.outcome = "error";
    const msg = describeError(e);
    if (!msg) return;
    pushMessage(turn.sessionKey, { role: "error", content: msg });
    if (sameView) {
      if (!preset && !input.value) input.value = text;
    }
  }

  /**
   * @param preset 预填文本（给出则不读输入框、也不清空草稿）
   * @param thinkingOverride 本轮思考档位覆盖（「问这个」入口传 "fast" 强制直接作答，
   *   不污染用户的全局深度思考偏好）
   */
  async function send(
    preset?: string,
    thinkingOverride?: AgentThinkingMode
  ): Promise<void> {
    const text = (preset ?? input.value).trim();
    if (!text) return;
    const existingKey = currentKey.value;
    if (existingKey && turns[existingKey]) return; // 同会话互斥：已有在途轮次
    const turnId = newClientId();
    const key = existingKey ?? `local:${turnId}`;
    if (!existingKey) currentKey.value = key;
    if (!preset) input.value = "";
    stoppedKeys[key] = false;
    clearUnread(currentSessionId.value);
    pushMessage(key, { role: "user", content: text });
    turns[key] = {
      turnId,
      sessionKey: key,
      sessionId: isLocalKey(key) ? null : key,
      controller: markRaw(new AbortController()),
      stopping: false,
      streaming: false,
      assistantIdx: -1,
      thinkingText: "",
      preset: !!preset,
      originalText: text,
      thinking: thinkingOverride ?? thinkingMode.value,
      outcome: null
    };
    const turn = turns[key];
    scrollChat();
    try {
      await runTurn(turn, text);
    } catch (e: unknown) {
      handleSendError(turn, e, text, !!preset);
    } finally {
      finishTurn(turn);
    }
  }

  async function regenerate(): Promise<void> {
    const key = currentKey.value;
    if (!key || turns[key]) return;
    const list = ensureMessages(key);
    const idx = list.length - 1;
    const target = list[idx];
    const sid = currentSessionId.value;
    if (!target || target.role !== "assistant" || !target.serverId || !sid)
      return;
    stoppedKeys[key] = false;
    turns[key] = {
      turnId: newClientId(),
      sessionKey: key,
      sessionId: sid,
      controller: markRaw(new AbortController()),
      stopping: false,
      streaming: false,
      assistantIdx: idx,
      thinkingText: "",
      regenerateId: target.serverId,
      targetIdx: idx,
      previous: target,
      preset: false,
      originalText: "",
      thinking: thinkingMode.value,
      outcome: null
    };
    const turn = turns[key];
    scrollChat();
    try {
      const turnResult = await runTurn(turn, "");
      if (!turnResult || turnResult.type === "cancelled") {
        turn.outcome = "cancelled";
        restorePrevious(turn);
      }
    } catch (e: unknown) {
      restorePrevious(turn);
      if (isCancelled(e)) {
        turn.outcome = "cancelled";
        return;
      }
      if (isTimeout(e)) cancelTurn(turn);
      turn.outcome = "error";
      const msg = describeError(e);
      if (msg) pushMessage(turn.sessionKey, { role: "error", content: msg });
    } finally {
      finishTurn(turn);
    }
  }

  const lastAssistantId = computed<string | null>(() => {
    const tail = messages.value[messages.value.length - 1];
    return tail && tail.role === "assistant" ? tail.id : null;
  });

  async function switchSession(id: string): Promise<void> {
    if (id === currentKey.value) {
      clearUnread(id);
      return;
    }
    switchSeq += 1;
    sessionLoadingId.value = null;
    // 该会话有在途轮次：直接用实时缓存切换，绝不 abort 流、也不拿旧的详情覆盖流式中间态
    if (turns[id]) {
      currentKey.value = id;
      traceRows.value = [];
      clearUnread(id);
      historyOpen.value = false;
      scrollChat();
      return;
    }
    const mine = ++switchSeq;
    traceRows.value = [];
    sessionLoadingId.value = id;
    try {
      const res = await getAgentSession(id);
      if (mine !== switchSeq) return;
      const detail = res.data;
      if (!turns[id]) {
        sessionCache[id] = detail.messages.flatMap(t => {
          const out: ChatMessage[] = [];
          if (t.user?.trim())
            out.push({
              id: newClientId(),
              role: "user",
              content: stripEmoji(t.user)
            });
          if (t.assistant?.trim()) {
            out.push({
              id: newClientId(),
              role: "assistant",
              content: stripEmoji(t.assistant),
              serverId: t.id
            });
          }
          return out;
        });
      }
      currentKey.value = detail.session_id;
      clearUnread(detail.session_id);
      void attachFeedbackRatings(detail.session_id);
      // 时间轴是旁路：trace 端点失败（旧后端 / 会话刚被清理）不影响文本回放
      try {
        const traces = await getAgentTraces(detail.session_id);
        if (mine === switchSeq) traceRows.value = traces.data;
      } catch {
        if (mine === switchSeq) traceRows.value = [];
      }
      historyOpen.value = false;
      scrollChat();
    } catch (e: unknown) {
      if (mine !== switchSeq) return;
      const msg = describeError(e);
      if (msg) {
        const key = currentKey.value ?? `local:${newClientId()}`;
        if (!currentKey.value) currentKey.value = key;
        pushMessage(key, { role: "error", content: msg });
      }
    } finally {
      if (mine === switchSeq) sessionLoadingId.value = null;
    }
  }

  async function attachFeedbackRatings(sid: string): Promise<void> {
    try {
      const res = await listAgentFeedback(sid);
      // 只贴回该会话自己的缓存：期间用户切到别的会话也不会串台
      if (!sessionCache[sid]) return;
      sessionCache[sid] = applyFeedbackRatings(
        sessionCache[sid],
        res.data.ratings ?? {}
      );
    } catch {
      // 读回失败不影响回放
    }
  }

  function resetSession(): void {
    currentKey.value = null;
    traceRows.value = []; // 新对话不带上一会话的 trace
    historyOpen.value = false;
    historyRefreshToken.value += 1;
  }

  return {
    messages,
    input,
    pending,
    sessionId,
    currentSessionId,
    traceRows,
    historyOpen,
    historyRefreshToken,
    listRef,
    bottomRef,
    sendDisabled,
    statusText,
    deepThinking,
    streaming,
    send,
    stopPending,
    regenerate,
    lastAssistantId,
    switchSession,
    resetSession,
    unreadSessionIds,
    unreadNotice,
    busySessionIds,
    sessionLoadingId,
    forgetSession
  };
}
