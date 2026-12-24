# -*- coding: utf-8 -*-
"""流式对话（SSE）的**编排层**（D144 块级 SSE，2026-12-01）。

这个模块回答三个问题，与已有的三层分工互不重叠：

===================  ==========================  ==========================
层                   模块                        回答的问题
===================  ==========================  ==========================
编排                 ``agent_loop``              一轮怎么跑（决策 / 工具 / 叙事）
叙事                 ``narrative_runner``        叙事怎么流（切小节 / 过护栏）
**传输**             **本模块**                  **怎么把一轮变成一条 SSE 流**
===================  ==========================  ==========================

为什么必须独立成模块：前两层都已在体量基线的边缘（见 ``scripts/guard_service_size.py``），
而「块 → SSE 帧」是**第三件事**，塞进任一层都会把那个模块顶破基线。

事件协议（前端按 ``event`` 分派；``data`` 恒为 JSON 对象）
------------------------------------------------------
============  ==========================================================
``meta``      ``{session_id, model}``——**第一个**事件。首轮新建会话时客户端
              此时才知道会话 id（否则中途失败就丢了对话上下文）。``model`` 是
              agent 档的模型名（读配置即可得，与 turn 里那个同值）。
              ⚠️ **用量不在这里**（#3759）：``usage`` / ``latency_ms`` 要等这一轮
              跑完才存在，提前写进 meta 只能是 0 或瞎猜——它们随 ``turn`` 事件到。
``block``     ``{type, text}``——已定稿的叙事小节（``summary`` /
              ``text`` / ``risk``）。结论块先到，这就是流式的收益。
``thinking``  ``{type: "thinking", text}``——模型思考增量（句级、已过护栏，
              #3518）。与正文分离、默认折叠；不参与叙事块结构。
``turn``      完整的一轮信封（``clarify`` / ``result`` / ``error`` /
              ``cancelled``），与 ``POST /api/agent/chat/`` 的 ``data``
              **同构**——这是**权威**结果：``blocks`` 含行级表格块，
              ``content`` 是整篇过滤后的正文，前端以它为准。
``error``     ``{message, error_code}``——服务端异常（如上游 503）。
============  ==========================================================

线程模型：为什么必须有工作线程
------------------------------
Flask 的响应体是在**视图返回之后**才被 WSGI 服务器迭代的，而那一刻请求上下文
已经销毁：``flask.g`` 失效、请求级 DB 会话已提交并关闭。故一轮对话必须在
**工作线程**里跑——它自己开 DB 会话、自己提交；主线程只把工作线程产出的块
转成 SSE 帧。

由此带来两条纪律：

1. **所有上下文相关的值必须在视图里先取好**（user_id / family_id /
   visible_ledger_ids / 会话行），工作线程**不碰** ``flask.g``；
2. **取消沿用既有机制**（#1714 的进程内注册表，跨线程可见）：客户端断开时
   主线程置位取消，工作线程在下一个检查点收尾——不新造一套。
"""

import json
import queue
import threading
from typing import Iterator, List, Optional

from loguru import logger

from app.core import database
from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import (
    cancellation,
    llm_free_quota,
    llm_selection,
    session_store,
    thinking_stream,
    turn_regenerate,
)
from app.services.ai_recognizer.agent_loop import run_agent

# 事件名（前端按此分派；改名字即改契约）
EVENT_META = 'meta'
EVENT_BLOCK = 'block'
EVENT_THINKING = 'thinking'
EVENT_TURN = 'turn'
EVENT_ERROR = 'error'

# 心跳间隔（秒）：模型思考期可能几十秒无输出，Nginx proxy_read_timeout
# 默认 60s 会掐断静默连接，故定期发一条 **SSE 注释帧**（以 ``:`` 开头，
# 任何 SSE 客户端都按标准忽略它）保活。注释帧不是事件，**不带 event 名**。
KEEPALIVE_SECONDS = 15.0

# 队列结束哨兵（用对象身份区分，不能用 None——事件字典本身不会是 None）
_SENTINEL = object()


def meta_model() -> str:
    """agent 档模型名（meta 事件的静态元数据）；缺配置时返回空串，不抛错。"""
    from app.services.ai_recognizer import llm, llm_providers

    try:
        return llm_providers.agent_model_name(llm.ARK_MODEL_AGENT)
    except Exception:  # noqa: BLE001 — 展示元数据，取不到就当没有
        return ''


def encode_sse(event: dict) -> str:
    """事件字典 → SSE 帧文本（``event:`` 行 + ``data:`` 行 + 空行收尾）。

    中文直出（``ensure_ascii=False``）：SSE 走 UTF-8，转义成 ``\\uXXXX`` 只是
    让体积翻倍，浏览器端不受益。**data 必须是单行**——JSON 序列化后换行已被
    转义为 ``\\n``，故不会破坏 SSE 的行协议。
    """
    name = str(event.get('event') or 'message')
    data = json.dumps(event.get('data'), ensure_ascii=False)
    return f'event: {name}\ndata: {data}\n\n'


def encode_keepalive() -> str:
    """心跳帧：SSE 注释行（``: keepalive``）。

    为什么用注释而不是普通事件：注释帧是 SSE 规范里的「保活帧」，客户端
    按标准忽略、不触发任何事件处理器——前端因此**不需要**为它写分支，
    也不会因为漏处理而把心跳当成一条消息渲染出来。
    """
    return ': keepalive\n\n'


def _event_name(block: dict) -> str:
    """块 → SSE 事件名。

    思考块（#3518）走**独立事件**而不是 ``block`` 的一种 type：老客户端按
    ``event`` 名分派、未知事件一律忽略（``agentStream.ts`` 的 default 分支），
    塞进 block 则会被旧前端当正文渲染——思考会污染答案。

    放在模块级而不是 ``stream_chat_turn`` 里：那个函数已贴着 NEW_FILE_LIMITS 的
    ``max_func`` 120 行，多一行就红（``scripts/guard_service_size.py``）。
    """
    return EVENT_THINKING if block.get('type') == thinking_stream.BLOCK_TYPE else EVENT_BLOCK


def stream_chat_turn(
    *,
    user_id: int,
    user_input: str,
    session_id: Optional[str],
    goal: Optional[str],
    turn_id: Optional[str],
    thinking_mode: str,
    family_id: int,
    visible_ledger_ids: List[int],
    regenerate_id: Optional[str] = None,
    selection=None,
    free_consumed: bool = False,
) -> Iterator[str]:
    """跑一轮对话，产出 SSE 帧文本（``meta`` → ``block``\\* → ``turn``/``error``）。

    Args:
        user_id: 当前用户 id（视图取好，工作线程不读 ``flask.g``）。
        user_input: 本轮用户输入。
        session_id: 续接的会话 id；缺省即新建（服务端生成）。
        goal: 分析目标（仅新建会话时生效）。
        turn_id: 本轮 id（取消按轮寻址，见 ``cancellation``）。
        thinking_mode: 思考档位（auto / fast / deep，D145）。
        family_id: 服务端权威家庭 id（P1：工具参数只认它）。
        visible_ledger_ids: 服务端权威可见账户集合（D127）。
        regenerate_id: 重新生成的目标消息 id（#3760）；给出时按该条的用户原话重跑，
            旧回答进历史分支（见 ``turn_regenerate``）。

    Yields:
        SSE 帧文本（含心跳注释帧）。

    异常语义：``SBException``（含上游 503、轮次闸）转成 ``error`` 事件——响应
    已经开始了，改不了 HTTP 状态码，故错误只能在流内表达；其余未预期异常按
    500 信封的固定文案表达，绝不把异常细节泄给客户端（``guard_error_envelope``
    的同一条纪律）。
    """
    events: queue.Queue = queue.Queue()
    # 会话 id 在新建时由服务端生成，视图不知道——工作线程拿到后回填，
    # 供「客户端断开」时按会话键置位取消。
    state = {'session_id': session_id}
    # 本轮是否**正常跑完**（收到终态事件）。只有「中途夭折」才置位取消——
    # 正常结束后再置位会留下一条无主的取消标志（虽然按时间戳口径不会
    # 误伤下一轮，但那是运气不是设计）。
    finished = {'done': False}

    def _push_block(block: dict) -> None:
        """叙事块的出口（``narrative_runner`` 的 ``on_block`` 回调）。"""
        events.put({'event': _event_name(block), 'data': block})

    def _emit_meta(sid: str) -> None:
        """会话行就绪即发 META：首轮新建会话时客户端此刻才知道 session_id。"""
        state['session_id'] = sid
        events.put({'event': EVENT_META, 'data': {'session_id': sid, 'model': meta_model()}})

    def _worker() -> None:
        """工作线程：开会话 → 跑一轮 → 提交 → 产出终态事件。"""
        try:
            turn = _run_turn(
                user_id=user_id,
                user_input=user_input,
                session_id=session_id,
                goal=goal,
                turn_id=turn_id,
                thinking_mode=thinking_mode,
                family_id=family_id,
                visible_ledger_ids=visible_ledger_ids,
                on_block=_push_block,
                on_meta=_emit_meta,
                regenerate_id=regenerate_id,
                selection=selection,
                free_consumed=free_consumed,
            )
            finished['done'] = True
            events.put({'event': EVENT_TURN, 'data': turn})
        except SBException as e:
            logger.warning('[agent.stream] 对话异常 code={} msg={}', e.code, e.message)
            finished['done'] = True
            events.put({'event': EVENT_ERROR, 'data': {'message': e.message, 'error_code': e.code}})
        except Exception:  # noqa: BLE001 — 未预期异常不得中断整条流
            logger.exception('[agent.stream] 流式对话未预期异常')
            finished['done'] = True
            events.put(
                {
                    'event': EVENT_ERROR,
                    'data': {
                        'message': ErrorCode.INTERNAL_ERROR.msg,
                        'error_code': ErrorCode.INTERNAL_ERROR.code,
                    },
                }
            )
        finally:
            events.put(_SENTINEL)

    threading.Thread(target=_worker, name='agent-sse', daemon=True).start()
    try:
        while True:
            try:
                item = events.get(timeout=KEEPALIVE_SECONDS)
            except queue.Empty:
                # 模型还在想：发心跳保活（注释帧，客户端按标准忽略）
                yield encode_keepalive()
                continue
            if item is _SENTINEL:
                return
            yield encode_sse(item)
    finally:
        # 客户端断开（生成器被关闭）→ 让服务端尽早收尾，不再烧后续模型调用。
        # 与取消端点是**同一套机制**（幂等），谁先到都生效。
        # 正常跑完的不置位（finished）：此时该轮已经落库，再置取消是自相矛盾。
        if not finished['done']:
            _request_stop(state.get('session_id'), turn_id)


def _run_turn(
    *,
    user_id: int,
    user_input: str,
    session_id: Optional[str],
    goal: Optional[str],
    turn_id: Optional[str],
    thinking_mode: str,
    family_id: int,
    visible_ledger_ids: List[int],
    on_block,
    on_meta,
    regenerate_id: Optional[str] = None,
    selection=None,
    free_consumed: bool = False,
) -> dict:
    """工作线程主体：开会话 →（重新生成时摘目标）→ 跑一轮 → 提交 → 返回信封.

    独立成函数只为体量：``stream_chat_turn`` 已贴着 ``max_func`` 120 行上限
    （``scripts/guard_service_size.py``），``regenerate_id`` 的分支塞不进那 0 行余量。

    ``on_meta(session_id)`` 在会话行就绪后**立刻**回调：首轮新建会话时客户端此刻才
    知道 session_id。提交时机仍由本函数决定（工作线程没有请求级 teardown 边界）。
    """
    # 免费档额度在视图层已消费；这里保证「没真正用掉」时退回且只退一次。
    refunded = {'done': False}

    def _refund_free() -> None:
        if free_consumed and not refunded['done']:
            refunded['done'] = True
            llm_free_quota.refund_free_quota(user_id)

    try:
        # 非请求上下文（工作线程）→ 独立会话，**提交时机由本函数决定**。
        with database.user_session() as db:
            row = session_store.load_or_create(
                db, session_id=session_id, user_id=user_id, goal=goal, first_message=user_input
            )
            on_meta(row.session_id)
            plan = turn_regenerate.begin(row, regenerate_id) if regenerate_id else None
            with llm_selection.bind_selection(selection):
                try:
                    turn = run_agent(
                        user_input=plan.user_text if plan else user_input,
                        session=row,
                        server_ctx={
                            'family_id': family_id,
                            'visible_ledger_ids': list(visible_ledger_ids),
                            # 第三方 skill 工具按调用者身份走自己的凭证/额度（内部键，模型不可伪造）
                            'user_id': user_id,
                        },
                        turn_id=turn_id,
                        thinking_mode=thinking_mode,
                        on_block=on_block,
                        # 本轮首个写点由 run_agent 打点、提交动作留在这里（见其 checkpoint 说明）：
                        # 新会话 INSERT 一 flush 就拿着 SQLite 写锁，而这之后就是秒级到分钟级的
                        # 模型调用——不在写点让出锁，别人的写会排队到 busy_timeout=30s 后报 locked。
                        checkpoint=db.commit,
                    )
                except Exception:
                    # 护栏拦截等异常路径：agent_loop 已把 checkpoint 提交的空 assistant 占位还原，
                    # 这里必须再提交一次，否则还原只停在内存里，空轮次永久留在会话历史。
                    db.commit()
                    raise
            turn = turn_regenerate.finish(row, plan, turn)
            # 成功才提交：异常路径下 close() 即回滚 → 「该轮从未发生」，与请求路径
            # teardown 的回滚口径一致。（本轮开始那次提交已落库，取消 / 异常时由
            # restore_session 还原为原值后再提交，见其 docstring。）
            db.commit()
        if isinstance(turn, dict) and turn.get('type') in ('error', 'cancelled'):
            _refund_free()
        return turn
    except Exception:
        _refund_free()
        raise


def _request_stop(session_id: Optional[str], turn_id: Optional[str]) -> None:
    """置位取消：优先按轮（``turn_id``），无轮 id 时退回按会话。

    会话键走时间戳比较（``is_cancelled_since``），故残留标志**不会**误伤下一轮：
    下一轮的起点更晚，判定为「本轮开始之前的置位」→ 不取消。
    """
    key = turn_id or session_id
    if not key:
        return
    cancellation.request_cancel(key)
    logger.info('[agent.stream] 客户端断开，置位取消 key={}', key)
