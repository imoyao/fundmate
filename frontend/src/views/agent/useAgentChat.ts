/**
 * 账本精灵的会话编排（#980 拆分产物）。
 *
 * 从 index.vue 抽出的东西只有一类：**「这一轮对话怎么走」的状态机**——
 * 消息列表、发送/停止两态、服务端权威 session_id、历史栏开合与刷新计数。
 * 渲染（消息长什么样、空态长什么样、输入区长什么样）在各自的组件里，
 * 页面外壳（index.vue）只负责把它们接起来。
 *
 * 四条不变量，改动时别破：
 * 1. **服务端权威会话（S2）**：`sessionId` 只 ← 后端下发的 `turn.session_id`，
 *    前端不自己生成、不落 localStorage；404（会话被清理/换端）时置 null，
 *    下一条消息由后端开新会话。
 * 2. **停止是两层**（#1714）：abort 管本地体验（请求断开、UI 即刻回空闲），
 *    `agentCancel` 管服务端（检查点收尾、不再烧后续模型调用）——缺一不可。
 *    取消按**本轮 turn_id** 寻址（2026-12-01）：首轮还没有 session_id，只有
 *    session 键时那个请求发不出去，服务端会照跑两次模型调用。
 * 3. **停止不留痕**：abort 后该轮不进消息列表，改用页头一句「已停止本轮分析」
 *    反馈，否则用户会以为「点了没反应」（但也不能弹错误气泡，那是验收 1）。
 * 4. **流式与非流式同体**（D144）：优先走块级 SSE（结论块先到），
 *    流式端点不可用时回落 `POST /api/agent/chat/`；两条路径拿到的是同一个
 *    一轮信封，故渲染口径共用 `turnToMessage`。
 */

import { computed, nextTick, ref, watch } from "vue";
import {
  agentCancel,
  agentChat,
  getAgentSession,
  listAgentFeedback
} from "@/api/agent";
import { AgentStreamError, agentChatStream } from "@/api/agentStream";
import type { AgentTurn } from "@/api/agent";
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

/**
 * 前端随机 id（#3757 起轮次与消息共用）。
 *
 * `crypto.randomUUID` 只在安全上下文可用（https / localhost）；非安全上下文（内网
 * IP 访问）回退到时间戳 + 随机串——只需在单次会话内不撞车，不是安全凭据。
 */
function newClientId(): string {
  const webCrypto = globalThis.crypto as Crypto | undefined;
  if (typeof webCrypto?.randomUUID === "function") {
    return webCrypto.randomUUID();
  }
  return `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * 最近的**可滚动祖先**（#1756）。
 *
 * 判据用计算样式的 `overflowY`（auto / scroll / overlay）+ 「内容确实溢出」，
 * 而不是写死某个类名：本页的滚动容器是布局层的 `.el-scrollbar__wrap`，
 * 它在父组件里、名字随时可能变，写死等于把滚动重新绑回布局。
 * 找不到就返回 null，由调用方退回 `scrollIntoView`。
 */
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

export function useAgentChat() {
  const messages = ref<ChatMessage[]>([]);
  const input = ref("");
  const pending = ref(false);
  /** 复合按钮防抖（#1714）：abort 已发出、等 catch 收尾的间隙 */
  const stopping = ref(false);
  /** 本轮被用户停止：停止后气泡消失，需一句明确反馈 */
  const stopped = ref(false);
  const sessionId = ref<string | null>(null);
  /**
   * 本轮是否开启深度思考（D168 修订 D145）：**二态**，不是三档。
   *
   * 用户在输入区要做的决策只有一个——这轮要不要它多想一会儿（见 agentThinking.ts
   * 的模块注释）。`thinkingMode` 是派生的接口值：开 → `deep`，关 → `fast`，
   * 前端**不再产生 `auto`**（旧客户端仍可按 auto 调用，服务端契约不变）。
   *
   * 逐轮可选：用户随时改，改完下一轮就用新档；记在 localStorage 里只为省掉
   * 「每次开页面重选一遍」，不是会话级设置（会话级要落库字段，本期不做）。
   */
  const deepThinking = ref<boolean>(loadDeepThinking());
  // 记住上次的选择（写盘失败静默，见 agentThinking.saveDeepThinking）
  watch(deepThinking, on => saveDeepThinking(on));
  /** 派生的接口档位：本轮请求真正带出去的值（唯一映射点） */
  const thinkingMode = computed(() => modeForDeep(deepThinking.value));
  /** 历史栏默认折叠（#1719）：未展开时不发任何列表请求 */
  const historyOpen = ref(false);
  /** 每完成一轮 / 新对话 +1，通知历史栏重拉列表 */
  const historyRefreshToken = ref(0);
  /** 消息滚动容器（.chat-list，页面内唯一滚动元素） */
  const listRef = ref<HTMLElement>();
  /** 滚动锚点（消息列末尾的空 div）：滚它比滚容器可靠——见 scrollChat */
  const bottomRef = ref<HTMLElement>();
  /** 本轮请求的控制器（abort 用，无需响应式） */
  let abortRef: AbortController | null = null;
  /** 本轮请求 id（取消端点按轮寻址；无需响应式） */
  let currentTurnId: string | null = null;

  /**
   * 通知服务端放弃本轮（fire-and-forget）。
   *
   * 一定带 turn_id：首轮与超时这两个场景都还没有可用的 session_id，只靠会话键
   * 等于不发请求（2026-12-01 修的就是这个洞）。失败静默——本地体验已由 abort 保证。
   */
  function cancelCurrentTurn(): void {
    const turnId = currentTurnId;
    if (!turnId) return;
    const req = { turn_id: turnId, session_id: sessionId.value ?? undefined };
    agentCancel(req).catch(() => undefined);
  }

  /**
   * 本轮是否已经收到**首个流式片段**（D144 / #3518）。
   *
   * 用途：收到内容后就不再显示「分析中」气泡——两者同时出现会让用户以为
   * 下面那段是「正在分析的中间态」，而不是答案本身。结论块先到正是流式的
   * 收益，那个气泡恰好会盖掉它。
   *
   * #3518 起**思考增量也算**：深度档的思考面板本身就是「在跑」的反馈，
   * 再叠一个「分析中」气泡反而重复；快档没有思考，气泡照旧（逻辑自洽）。
   */
  const streaming = ref(false);

  /**
   * 复合按钮可用性（#1714 UI 复核）：空闲按输入内容判断；思考中只有 abort 已发出、
   * 等 catch 收尾的瞬间（stopping）不可点，用于防连点——其余时候必须可点（点了就是停止）
   */
  const sendDisabled = computed(() =>
    pending.value ? stopping.value : input.value.trim().length === 0
  );

  /**
   * 状态一句话：**只在需要时出现**（思考中 / 刚被停止）。空闲返回空串，
   * 调用方据此不渲染那一行——常驻的「回车发送 · 信息不全会先确认」是噪音，
   * 快捷键说明留在输入框 placeholder 里。
   *
   * 2026-12（D168）：等待文案跟着开关走。同一条「约 10~60 秒」在快档下是错的
   * （实测整轮 3s 级），在深度档下又是低估（首字就可能 50s）——用户刚点的那个开关
   * 就是他此时最想确认的东西，文案必须认它。
   */
  const statusText = computed(() => {
    if (pending.value) {
      if (streaming.value) return "正在生成中，已给出的部分可以先看";
      return deepThinking.value
        ? "深度思考中：先想再答，首字可能要 20~50 秒"
        : "正在整理分析结果，约 2~5 秒";
    }
    if (stopped.value) return "已停止本轮分析，可直接再问";
    return "";
  });

  /**
   * 滚到最新一条（#1756 二次修正）。
   *
   * ⚠️ `scrollIntoView({ block: "end" })` **在这页上滚动量为 0**：末尾锚点
   * `.chat-bottom` 被 sticky 的输入 dock 压着，但它在**滚动视口里仍是「可见」**的
   * （实测 1440×900：内容溢出 131px、锚点 bottom=867 < 视口底 900）——浏览器据此
   * 判定「已经在视口内」⇒ 一行都不滚。表现就是用户说的「最新输出跑到输入框后面，
   * 根本看不到」：`scrollTop` 恒为 0。
   *
   * 因此只用它**找到滚动容器**（这一步是与布局解耦的：谁 overflow 由浏览器说），
   * 再显式把该容器滚到底。容器找不到时仍退回 `scrollIntoView`（无害的兜底）。
   */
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

  /** 唯一分配消息 id 的入口（流式替换 / 历史回放都必须经过这里或保留其 id） */
  function pushMessage(msg: ChatMessageDraft): void {
    messages.value.push({ ...msg, id: newClientId() });
    scrollChat();
  }

  /**
   * 停止当前分析（#1714 L1+L2）：abort 管体验（请求断开、UI 即刻回空闲），
   * cancel 端点管服务端（检查点收尾，不再烧后续模型调用）——两层解耦，缺一不可。
   */
  function stopPending(): void {
    if (!abortRef || stopping.value) return;
    stopping.value = true;
    stopped.value = true;
    cancelCurrentTurn();
    abortRef.abort();
  }

  /**
   * 发一轮：**优先块级 SSE**（D144），流式端点不可用时回落非流式。
   *
   * 降级判据只有「端点不存在」类状态码（404 / 405 / 501）：
   * - 404 也可能是「会话不存在」（服务端在**开跑前**就 404，故不会烧 token），
   *   回落重试一次仍 404，结论一致、无额外成本；
   * - 429 / 5xx **不回落**——那意味着这轮可能已经跑了一半，回落会重复消耗
   *   token、还可能留下两条回答。
   *
   * 两条路径拿到的是同一个一轮信封（`AgentTurn`），故渲染口径共用
   * `turnToMessage`，不会「同一轮回答在两条路径下长得不一样」。
   */
  async function runTurn(
    text: string,
    signal: AbortSignal,
    opts: { regenerateId?: string; targetIdx?: number } = {}
  ): Promise<AgentTurn | null> {
    const payload = {
      message: text,
      // S2 服务端权威会话：首轮不带 id，之后回带后端下发的 session_id，状态不落地前端
      session_id: sessionId.value ?? undefined,
      // 本轮 id：首轮也能被取消（session_id 此时还不存在）
      turn_id: currentTurnId ?? undefined,
      // 本轮思考档位（D168）：由「深度思考」开关派生——开=deep / 关=fast，
      // 前端不再产生 auto（接口契约仍保留 auto 给旧客户端）
      thinking: thinkingMode.value,
      // 重新生成（#3760）：服务端按该条的用户原话重跑，旧回答进历史分支（variants）
      regenerate_id: opts.regenerateId
    };
    // 助手消息在消息列表里的下标：**首个块到达时**才建（-1 = 还没建）。
    // 必须记下标而不是「取最后一条」——用户那条提问也在列表里，取最后一条
    // 会把提问覆盖成回答（实测级 bug：提问消失、只剩答案）。
    // 重新生成（#3760）时由调用方传入目标下标：就地覆盖那一条，不新增气泡。
    let assistantIdx = opts.targetIdx ?? -1;
    /** 写入助手消息（建或更新） */
    const writeAssistant = (msg: ChatMessageDraft): void => {
      if (assistantIdx < 0) {
        pushMessage(msg);
        assistantIdx = messages.value.length - 1;
        return;
      }
      // 权威 turn 是整条替换：沿用流式中间态的 id，否则动作条寻址在落地那一刻失效；
      // 赞踩态也带过去（重新生成不换 message_id ⇒ 库里那一行还是它，按钮该照旧亮着）
      const previous = messages.value[assistantIdx];
      messages.value[assistantIdx] = {
        ...msg,
        id: previous.id,
        ...(previous.rating ? { rating: previous.rating } : {})
      };
      scrollChat();
    };
    /**
     * 本轮已收到的思考（#3518，句级累积）。
     *
     * 必须留在闭包里而不是塞进 ref 数组元素：`turn` 到达时 `writeAssistant`
     * 会用权威信封**整条替换**消息，只有这里的副本能把它带过去。
     */
    let thinkingText = "";
    /** 本轮终态信封（#3760：重新生成据此判断「被取消」要还原原回答） */
    let finalTurn: AgentTurn | null = null;
    /** 思考增量：先建消息承载，后续片段追加（与 onBlock 的建消息口径一致） */
    const writeThinking = (piece: string): void => {
      thinkingText += stripEmoji(piece);
      streaming.value = true;
      if (assistantIdx < 0) {
        writeAssistant({
          role: "assistant",
          content: "",
          blocks: [],
          thinking: thinkingText
        });
        return;
      }
      const cur = messages.value[assistantIdx];
      messages.value[assistantIdx] = { ...cur, thinking: thinkingText };
      scrollChat();
    };
    try {
      await agentChatStream(
        payload,
        {
          onMeta: sid => {
            sessionId.value = sid;
          },
          onBlock: block => {
            // 增量块只含文本小节；先建一条助手消息承载它
            if (assistantIdx < 0) {
              writeAssistant({ role: "assistant", content: "", blocks: [] });
            }
            streaming.value = true;
            const cur = messages.value[assistantIdx];
            messages.value[assistantIdx] = {
              ...cur,
              blocks: [...(cur.blocks ?? []), toStreamBlock(block)]
            };
            scrollChat();
          },
          onThinking: piece => {
            writeThinking(piece);
          },
          onTurn: turn => {
            sessionId.value = turn.session_id;
            finalTurn = turn;
            // 取消轮（#3760）：重新生成被服务端取消时，那一条要还原成原回答（调用方处理）
            if (turn.type === "cancelled" && opts.targetIdx !== undefined)
              return;
            // 权威结果：整篇过滤后的正文 + 行级表格块（前端以它为准）
            const msg = turnToMessage(turn);
            // 思考不随 turn 下发（不落库）：把本轮已收到的带过去，否则面板整块消失
            if (thinkingText) msg.thinking = thinkingText;
            writeAssistant(msg);
          },
          onError: err => {
            writeAssistant({ role: "error", content: err.message });
          }
        },
        signal
      );
    } catch (e: unknown) {
      const fallBack =
        e instanceof AgentStreamError &&
        assistantIdx < 0 &&
        [404, 405, 501].includes(e.status);
      if (!fallBack) throw e;
      // 降级到非流式端点（后端尚未部署流式版本时的兼容路径）
      const res = await agentChat(payload, signal);
      const turn: AgentTurn = res.data;
      sessionId.value = turn.session_id;
      finalTurn = turn;
      if (!(turn.type === "cancelled" && opts.targetIdx !== undefined)) {
        writeAssistant(turnToMessage(turn));
      }
    }
    return finalTurn;
  }

  /**
   * 发一轮：`preset` 给定时用它（chips / 空态示例），否则取输入框内容并清空。
   * 返回值在**所有路径**都会 resolve（含被停止），调用方可直接 await 后聚焦输入框。
   */
  async function send(preset?: string): Promise<void> {
    const text = (preset ?? input.value).trim();
    if (!text || pending.value) return;
    if (!preset) input.value = "";
    pushMessage({ role: "user", content: text });

    pending.value = true;
    stopping.value = false;
    stopped.value = false; // 新一轮开始，清掉上一轮的「已停止」提示
    streaming.value = false; // 新一轮开始，清掉上一轮的「已给出部分内容」态
    const controller = new AbortController();
    abortRef = controller;
    currentTurnId = newClientId();
    scrollChat();
    try {
      await runTurn(text, controller.signal);
    } catch (e: unknown) {
      // 用户主动停止（L1 abort）：UI 即刻回空闲，不弹错误气泡（验收 1）
      if (isCancelled(e)) {
        return; // finally 仍执行（pending 复位等）
      }
      // 前端超时 ≠ 后端该继续：补齐取消，别让整轮在服务端空跑、还把结果落库。
      // 文案仍按超时给（用户确实等太久了），只是顺手把上游停掉。
      if (isTimeout(e)) cancelCurrentTurn();
      // 会话失效（404：被清理 / 换端）→ 落回新开会话，下一条消息自动重建
      if ((e as { response?: { status?: number } })?.response?.status === 404) {
        sessionId.value = null;
      }
      const msg = describeError(e);
      if (msg) {
        pushMessage({ role: "error", content: msg });
        // #3859：失败把原文回填输入框（用户可直接回车重发，不必重打整段问题）。
        // 仅当不是 preset（chips 预置）且输入框仍为空时回填，避免覆盖用户已改的新草稿。
        if (!preset && !input.value) input.value = text;
      }
    } finally {
      pending.value = false;
      stopping.value = false;
      abortRef = null;
      currentTurnId = null;
      historyRefreshToken.value += 1; // 会话有了新轮次，历史栏重拉（面板关闭时也只是白拉一次）
    }
  }

  /**
   * 重新生成最后一条回答（#3760）：以同一用户问题重跑一轮，原回答进「历史回答」分支。
   *
   * 三条约束（与 #3760 的最小版一致）：
   * - **只对最后一条 assistant**：`lastAssistantId` 之外的卡片不显示按钮（服务端也会 400）；
   * - **就地覆盖**：不新增用户气泡（问题没变），目标下标交回 `runTurn` 覆盖那一条；
   * - **取消/失败要还回去**：重跑期间屏幕上仍是上一版答案（不闪空白），服务端取消
   *   （那轮从未发生）或请求失败时把原消息整条还原，不让用户的白等变成「答案消失」。
   */
  async function regenerate(): Promise<void> {
    if (pending.value) return;
    const idx = messages.value.length - 1;
    const target = messages.value[idx];
    const session = sessionId.value;
    if (!target || target.role !== "assistant" || !target.serverId || !session)
      return;

    // 旧回答在服务端已被归档进 variants，前端**不动**当前气泡：新回答的首个块 / 权威
    // turn 到达时由 runTurn 就地替换它。这样重跑期间屏幕上仍是上一版答案（不闪空白），
    // 被取消 / 失败时它本来就还在，不必「还原」。
    const previous = target;
    pending.value = true;
    stopping.value = false;
    stopped.value = false;
    streaming.value = false;
    const controller = new AbortController();
    abortRef = controller;
    currentTurnId = newClientId();
    scrollChat();
    try {
      const turn = await runTurn("", controller.signal, {
        regenerateId: target.serverId,
        targetIdx: idx
      });
      // 服务端取消轮（type=cancelled）：那一轮从未发生、原回答仍在库里 → 把界面还回去
      if (!turn || turn.type === "cancelled") messages.value[idx] = previous;
    } catch (e: unknown) {
      // 用户停止 / 超时 / 失败：原回答还在服务端（取消时还原），前端整条还回去
      if (isCancelled(e)) {
        messages.value[idx] = previous;
        return;
      }
      if (isTimeout(e)) cancelCurrentTurn();
      messages.value[idx] = previous;
      const msg = describeError(e);
      if (msg) pushMessage({ role: "error", content: msg });
    } finally {
      pending.value = false;
      stopping.value = false;
      abortRef = null;
      currentTurnId = null;
      historyRefreshToken.value += 1;
    }
  }

  /** 最后一条助手消息的本地 id（重新生成按钮只对它出现）；末尾不是助手则 null */
  const lastAssistantId = computed<string | null>(() => {
    const tail = messages.value[messages.value.length - 1];
    return tail && tail.role === "assistant" ? tail.id : null;
  });

  /**
   * 点击历史条目：拉详情回放并切换续聊（#1719）。
   * 回放只还原文本轮次——指标 chips 属当轮工具返回，未持久化到 messages，不伪造。
   *
   * 赞踩要**读回**（2026-12-19 用户「加上」）：不读回的话刷新 / 重进会话后按钮
   * 一律回到「未表态」，而库里其实有那一行。键取服务端消息 id（`serverId`），
   * 所以回放时把 `messages[].id` 带成 serverId——它才是反馈的唯一键。
   */
  async function switchSession(id: string): Promise<void> {
    if (pending.value || id === sessionId.value) return;
    pending.value = true;
    try {
      const res = await getAgentSession(id);
      const detail = res.data;
      sessionId.value = detail.session_id;
      messages.value = detail.messages.flatMap(t => {
        const out: ChatMessage[] = [];
        // 后端只存 user/assistant 文本，回放时发本地 id（同一会话内稳定）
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
            // 服务端消息 id（#3760）：赞踩 / 重新生成的寻址键，回放时必须带回来
            serverId: t.id
          });
        }
        return out;
      });
      // 不 await：读回是附属信息，回放本身不该等它（后端慢 / 不可达时整段历史迟迟不出现）
      void attachFeedbackRatings(detail.session_id);
      historyOpen.value = false;
      scrollChat();
    } catch (e: unknown) {
      const msg = describeError(e);
      if (msg) pushMessage({ role: "error", content: msg });
    } finally {
      pending.value = false;
    }
  }

  /**
   * 读回本人在该会话里的赞踩并贴到消息上（刷新 / 回放后按钮照旧亮着）。
   *
   * 失败**静默**：读回只是让按钮预先亮起来，拿不到就当「都没表态」——
   * 用户照样能点，不该因为一条附属信息把整段回放打断（错误气泡会盖掉原文）。
   */
  async function attachFeedbackRatings(sid: string): Promise<void> {
    try {
      const res = await listAgentFeedback(sid);
      // 期间用户可能又切了会话 / 新对话：只贴到仍是这个会话的那份列表上
      if (sessionId.value !== sid) return;
      messages.value = applyFeedbackRatings(
        messages.value,
        res.data.ratings ?? {}
      );
    } catch {
      // 读回失败不影响回放（见上）
    }
  }

  function resetSession(): void {
    messages.value = [];
    sessionId.value = null; // 下一条消息由服务端开新会话
    stopped.value = false; // 新对话不留上一轮的「已停止」提示
    historyOpen.value = false; // 新对话即收起历史栏（工具栏与面板内按钮同路径）
    historyRefreshToken.value += 1;
  }

  return {
    messages,
    input,
    pending,
    sessionId,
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
    resetSession
  };
}
