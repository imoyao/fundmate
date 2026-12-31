# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/9/26
# File : views.py
"""账本精灵对话端点（#1121 S1；S2 起服务端权威会话）.

路由：POST /api/agent/chat/（尾斜杠；不在 check_api_conventions 例外清单内）
      POST /api/agent/chat/stream/（D144 块级 SSE）
      GET  /api/agent/sessions/、GET /api/agent/sessions/{session_id}/（#1719 历史栏读路径）
      GET  /api/agent/sessions/{session_id}/traces/（D176 历史决策时间轴）
      DELETE /api/agent/sessions/{session_id}/（2026-11 用户反馈「历史记录无法删除」）
三态响应：data = {type: clarify|result|error, content, data?, missing_params?, session_id}
S2 契约演化（#1121 步骤卡 #4 文档化，同 PR 已同步前端 / 测试）：
- 请求 {message, session_id?, goal?}：不再回传 session_state（状态服务端持有），
  session_id 缺省即新建（服务端生成 uuid），提供但不存在 / 越权 → 404；
- 响应三态统一携带 session_id，前端下轮回带即可续接（修 P2 丢历史 / P4 可篡改）。

鉴权：非白名单接口，需登录（core/auth.py 注入 g.current_user / g.family_id）。
越权防护（P1）：工具执行所需的 family_id 一律取服务端上下文 get_family_id()，
模型 / 客户端回传的参数只是候选值，由 ToolExecutor 强制覆盖（tools.apply_server_context）。
"""

from apiflask import APIBlueprint
from flask import Response, g, jsonify, request
from loguru import logger

from app.core import database  # 晚绑定：属性在调用时解析（#1608）
from app.core.auth import get_family_id
from app.core.exceptions import SBException
from app.core.validation import parse_body, parse_query
from app.domains.agent.schemas import (
    AgentCancelRequest,
    AgentChatRequest,
    AgentFeedbackListQuery,
    AgentFeedbackRequest,
    AgentFeedbackWithdrawQuery,
)
from app.domains.ledgers.access import visible_ledger_id_set
from app.services.ai_recognizer import (
    agent_concurrency,
    agent_feedback,
    agent_memory,
    agent_trace_reader,
    cancellation,
    chat_stream,
    llm_free_quota,
    llm_selection,
    llm_user_scope,
    session_purge,
    session_store,
    turn_messages,
    turn_regenerate,
)
from app.services.ai_recognizer.agent_loop import run_agent
from app.services.ai_recognizer.capability_catalog import (
    GROUP_LABELS,
    build_capability_catalog,
    catalog_summary,
)
from app.services.ai_recognizer.skills_bridge import skills_enabled

agent_bp = APIBlueprint('agent', __name__, url_prefix='/api/agent')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


@agent_bp.post('/chat/', strict_slashes=False)
def agent_chat():
    """单轮对话：返回 clarify / result / error 三态（均含 session_id）；闸门在第 4 道前判并发。"""
    user_id = _current_user_id()
    payload = parse_body(AgentChatRequest)
    free_consumed = False
    lease = None
    try:
        with database.user_session() as db:
            selection = llm_user_scope.resolve_user_selection(db, user_id)
            llm_user_scope.assert_selection_available(user_id, selection)
            lease = agent_concurrency.acquire(user_id, payload.session_id, turn_id=payload.turn_id)
            if selection.kind == llm_selection.OPENROUTER_FREE:
                llm_free_quota.consume_free_quota(user_id)
                free_consumed = True
            session_row = session_store.load_or_create(
                db,
                session_id=payload.session_id,
                user_id=user_id,
                goal=payload.goal,
                # 首条输入即历史栏标题（只在新建会话时生效，见 session_store 注释）
                first_message=payload.message,
            )
            # 重新生成（#3760）：摘掉最后一条、按它的用户原话重跑，旧回答进历史分支（见 turn_regenerate）
            plan = turn_regenerate.begin(session_row, payload.regenerate_id) if payload.regenerate_id else None
            with llm_selection.bind_selection(selection):
                out = run_agent(
                    user_input=plan.user_text if plan else payload.message,
                    session=session_row,
                    # P1：服务端权威上下文——family_id 覆盖工具候选值（D125：private 账户下
                    # 会是过宽作用域）；visible_ledger_ids 同理（#3246/D127）；user_id 给第三方
                    # skill 走「谁调用烧谁额度」，是内部键、模型伪造会被 apply_server_context 剔除。
                    server_ctx={
                        'family_id': get_family_id(),
                        'visible_ledger_ids': sorted(visible_ledger_id_set(db)),
                        'user_id': user_id,
                    },
                    # 本轮 id（可选）：带了它，客户端在首轮（还没有 session_id 时）也能定向取消
                    turn_id=payload.turn_id,
                    # 深度思考档位（D145）：auto / fast / deep，缺省 auto（= 引入前的行为）
                    thinking_mode=payload.thinking or 'auto',
                    # 本轮首个写点由 run_agent 打点、提交动作仍由**请求边界**执行（§2.13 不破例）：
                    # 视图只把「提交这一动作」作为回调交出去，自己不 commit。
                    checkpoint=db.commit,
                )
            out = turn_regenerate.finish(session_row, plan, out)
    except Exception:
        if free_consumed:
            llm_free_quota.refund_free_quota(user_id)
        raise
    finally:
        if lease:
            lease.release()
    if free_consumed and out.get('type') in ('error', 'cancelled'):
        llm_free_quota.refund_free_quota(user_id)
    return jsonify({'data': out, 'message': 'ok'})


@agent_bp.post('/chat/stream/', strict_slashes=False)
def agent_chat_stream():
    """块级 SSE 流式对话（D144）：与 ``/chat/`` 同体不同形，闸门/归属校验在流开始前。"""
    user_id = _current_user_id()
    payload = parse_body(AgentChatRequest)
    lease = None
    free_consumed = False
    handed_off = False
    try:
        with database.user_session() as db:
            selection = llm_user_scope.resolve_user_selection(db, user_id)
            llm_user_scope.assert_selection_available(user_id, selection)
            lease = agent_concurrency.acquire(user_id, payload.session_id, turn_id=payload.turn_id)
            if selection.kind == llm_selection.OPENROUTER_FREE:
                llm_free_quota.consume_free_quota(user_id)
                free_consumed = True
            if payload.session_id:
                row = session_store.get_owned(db, session_id=payload.session_id, user_id=user_id)
                if payload.regenerate_id:
                    turn_messages.regenerate_index(row.messages, payload.regenerate_id)
            family_id = get_family_id()
            visible_ledger_ids = sorted(visible_ledger_id_set(db))
        stream = agent_concurrency.LeaseStream(
            chat_stream.stream_chat_turn(
                user_id=user_id,
                user_input=payload.message,
                session_id=payload.session_id,
                goal=payload.goal,
                turn_id=payload.turn_id,
                thinking_mode=payload.thinking or 'auto',
                family_id=family_id,
                visible_ledger_ids=visible_ledger_ids,
                regenerate_id=payload.regenerate_id,
                selection=selection,
                free_consumed=free_consumed,
            ),
            lease,
        )
        resp = Response(
            stream,
            content_type='text/event-stream; charset=utf-8',
            headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
        )
        handed_off = True
        return resp
    except Exception:
        if free_consumed:
            llm_free_quota.refund_free_quota(user_id)
        raise
    finally:
        if lease and not handed_off:
            lease.release()


@agent_bp.post('/chat/cancel/', strict_slashes=False)
def agent_chat_cancel():
    """标记本轮 / 本会话取消（#1714 L2）：正在跑的 run_agent 在下一检查点提前收尾.

    协作式取消的语义边界：单次模型 HTTP 调用发出即不可中断，能停的是
    「下一步要不要继续」——本端点只置位，检查点在 run_agent 的决策后 / 工具后 /
    叙事之后（前两处省后续调用，第三处省「答案照常落库」，见 agent_loop）。

    两种寻址（schema 保证至少给一个）：
    - ``turn_id``（2026-12-01 新增，推荐）：按**本轮**取消，首轮同样有效。
      归属校验只在注册表已登记该轮时做（登记发生在 run_agent 入口）——未登记
      要么是竞态窗口（请求还在路上），要么该轮已结束；两种情况都置位：前者正是
      要补的窗口，后者是无害的一次性标志。不登记归属时也不返回存在性差异，
      故 404 只代表「这一轮属于别人」。
    - ``session_id``（旧客户端）：只取消本轮开始之后置位的标志，口径未变。

    零成本端点：不进限流 / 熔断 / 预算闸（不发模型调用），但登录与归属校验
    （get_owned，404 口径与 chat 同源，防越权探测）一个不少。
    """
    user_id = _current_user_id()
    payload = parse_body(AgentCancelRequest)
    turn_id = (payload.turn_id or '').strip()
    if turn_id:
        owner = cancellation.turn_session(turn_id)
        if owner:
            with database.user_session() as db:
                session_store.get_owned(db, session_id=owner, user_id=user_id)
        cancellation.request_cancel(turn_id)
        logger.info('[agent.cancel] 收到取消请求，turn={} session={}', turn_id, owner or '-')
        return jsonify({'data': {'session_id': owner, 'turn_id': turn_id}, 'message': 'ok'})

    session_id = (payload.session_id or '').strip()
    with database.user_session() as db:
        session_store.get_owned(db, session_id=session_id, user_id=user_id)
    cancellation.request_cancel(session_id)
    logger.info('[agent.cancel] 收到取消请求，session={}', session_id)
    return jsonify({'data': {'session_id': session_id}, 'message': 'ok'})


@agent_bp.get('/capabilities/', strict_slashes=False)
def agent_capabilities():
    """Agent 能力清单（#3742）：工具 + Skill + 连接器单一真源，注册即发现。

    只读、无副作用：聚合后端已注册的能力，前端所有展示端（空态目录 / 能力抽屉 /
    对话中浮现）都从本端点消费，不再硬编码。清单本身与用户无关，但沿用全站鉴权
    （非白名单接口），避免未登录探测系统能力面。

    不做工具调用、不触发模型。``SKILLS_ENABLED`` 关闭时剔除 Skill 条目——
    关闭的框架不会被 Agent 加载，展示成可点卡片＝空入口；过滤放在真源，
    前端只渲染「后端说能用的」。
    """
    user_id = _current_user_id()
    skills_on = skills_enabled()
    # user_id 只用于一条只读判断：该用户已连接哪些第三方服务（connected 字段）。
    # 清单本身**不随连接态隐藏条目**（隐藏 = 用户不知道有这能力 = 不会去连）。
    capabilities = build_capability_catalog(include_skills=skills_on, user_id=user_id)
    payload = {
        'capabilities': capabilities,
        'group_labels': GROUP_LABELS,
        'summary': catalog_summary(capabilities),
        'skills_enabled': skills_on,
    }
    return jsonify({'data': payload, 'message': 'ok'})


@agent_bp.get('/sessions/', strict_slashes=False)
def agent_sessions():
    """本人历史会话列表（#1719 历史栏读路径）：分页 page/per_page，按更新时间倒序。

    读路径纪律：按 user_id 索引过滤 + 分页，请求路径禁止无条件全表扫描；
    列表项不含 messages（只给 preview），行体积与会话长度无关。

    检索（2026-11-23）：可选 ``q``，只匹配会话标题 title。空 / 纯空白视为不过滤；
    长度与通配符转义都在 ``ai_recognizer/session_list.py`` 收口（口径与边界见其模块注释）。
    """
    user_id = _current_user_id()
    page = request.args.get('page', 1, type=int) or 1
    per_page = request.args.get('per_page', 20, type=int) or 20
    page = max(page, 1)
    per_page = max(1, min(per_page, 100))
    keyword = request.args.get('q', '')
    with database.user_session() as db:
        items, total = session_store.list_sessions(db, user_id=user_id, keyword=keyword, page=page, per_page=per_page)
    return jsonify({'data': items, 'total': total, 'page': page, 'per_page': per_page, 'message': 'ok'})


@agent_bp.get('/sessions/<session_id>/', strict_slashes=False)
def agent_session_detail(session_id: str):
    """单会话详情（#1719 回放）：含 messages 原文；越权 / 不存在一律 404。

    归属校验与 chat 同口径（session_store.get_owned，404 不泄露存在性）。
    """
    user_id = _current_user_id()
    with database.user_session() as db:
        row = session_store.get_owned(db, session_id=session_id, user_id=user_id)
        payload = session_store.to_detail(row)
    return jsonify({'data': payload, 'message': 'ok'})


@agent_bp.get('/sessions/<session_id>/traces/', strict_slashes=False)
def agent_session_traces(session_id: str):
    """单会话决策 trace（D176）：按时间正序的历史时间轴；越权 / 不存在一律 404。

    只读既有脱敏字段，不回传工具返回值；查询与投影在 agent_trace_reader，
    视图层保持 orm_queries=0（check_view_thickness 口径）。
    """
    user_id = _current_user_id()
    with database.user_session() as db:
        session_store.get_owned(db, session_id=session_id, user_id=user_id)
        rows = agent_trace_reader.session_trace_rows(db, session_id)
    return jsonify({'data': rows, 'message': 'ok'})


@agent_bp.delete('/sessions/<session_id>/', strict_slashes=False)
def agent_session_delete(session_id: str):
    """删除单会话（2026-11 用户反馈「历史记录无法删除」）：连同决策 trace 一并删除.

    归属校验与读路径同口径（``session_store.get_owned``，404 不泄露存在性）；
    重复删除同一 id 第二次得到 404 —— 语义是「本次请求没有删掉任何东西」，
    前端只在 2xx 时移除列表条目，因此不需要区分「已删过」与「从不存在」。
    """
    user_id = _current_user_id()
    with database.user_session() as db:
        session_purge.delete_owned(db, session_id=session_id, user_id=user_id)
    return jsonify({'data': {'session_id': session_id, 'deleted': True}, 'message': 'ok'})


@agent_bp.get('/memories/', strict_slashes=False)
def agent_memories():
    """本人长期记忆列表（D149）：按注入优先级排序，不分页（单用户上限 20 条）。

    ``value`` 已在服务层反序列化（列表键返回数组），前端不必知道存储形态。
    只读 + 删除，**不提供写端点**：记忆只能从对话产生，开放 POST 等于给前端
    开一条绕过 ``agent_memory.normalize`` 白名单的写入口（与 D124 相反）。
    """
    user_id = _current_user_id()
    with database.user_session() as db:
        items = agent_memory.list_for_user(db, user_id=user_id)
    return jsonify({'data': items, 'message': 'ok'})


@agent_bp.delete('/memories/<int:memory_id>/', strict_slashes=False)
def agent_memory_delete(memory_id: int):
    """删除单条记忆；不属于当前用户一律 404（不泄露存在性，与 session 同口径）。"""
    user_id = _current_user_id()
    with database.user_session() as db:
        agent_memory.delete_owned(db, memory_id=memory_id, user_id=user_id)
    return jsonify({'data': {'memory_id': memory_id, 'deleted': True}, 'message': 'ok'})


@agent_bp.delete('/memories/', strict_slashes=False)
def agent_memories_clear():
    """清空本人全部记忆（前端「全部清除」），返回删除条数。

    与单删的区别：清空是幂等的「把这块清干净」，空表时返回 0 而不是 404——
    用户点「全部清除」时表已经是空的，报错没有意义。
    """
    user_id = _current_user_id()
    with database.user_session() as db:
        deleted = agent_memory.clear(db, user_id=user_id)
    return jsonify({'data': {'deleted': deleted}, 'message': 'ok'})


@agent_bp.post('/feedback/', strict_slashes=False)
def agent_feedback_submit():
    """消息赞踩反馈（#3758 P1）：二元、幂等 upsert、带会话归属校验.

    幂等口径：同一 (user_id, message_id) 只一行——重复提交 / 换赞踩改这一行，
    不新增行（库级唯一键保证，见 ``agent_feedback.record``）。撤销见同路径的
    DELETE（用户 2026-12-19：误点一次就撤销不了「肯定不行」）。
    归属校验复用 chat 的 404 口径（不泄露会话存在性）。
    """
    user_id = _current_user_id()
    payload = parse_body(AgentFeedbackRequest)
    with database.user_session() as db:
        row = agent_feedback.record(
            db,
            user_id=user_id,
            session_id=payload.session_id,
            message_id=payload.message_id,
            rating=payload.rating,
        )
        data = {'session_id': row.session_id, 'message_id': row.message_id, 'rating': row.rating}
    return jsonify({'data': data, 'message': 'ok'})


@agent_bp.get('/feedback/', strict_slashes=False)
def agent_feedback_list():
    """读回本人某会话里已表态的赞踩（刷新 / 回放历史会话后回填按钮态）.

    返回 `{session_id, ratings: {message_id: rating}}` —— 整段会话一次取回，
    不给每个按钮各查一次。归属校验与写入同口径（他人 / 不存在 404）。
    """
    user_id = _current_user_id()
    payload = parse_query(AgentFeedbackListQuery)
    with database.user_session() as db:
        ratings = agent_feedback.ratings_for_session(db, user_id=user_id, session_id=payload.session_id)
    return jsonify({'data': {'session_id': payload.session_id, 'ratings': ratings}, 'message': 'ok'})


@agent_bp.delete('/feedback/', strict_slashes=False)
def agent_feedback_withdraw():
    """撤销本人对某条消息的赞踩（用户 2026-12-19 要求：误点一次也要能撤销）.

    幂等：本来就未表态（没有那一行）返回 ``withdrawn: false`` 而不是 404——
    撤销要的是「变成没表态」这个状态，连点第二次本就无事可做；
    归属由 ``user_id`` 过滤收口（唯一键含 user_id，他人的行匹配不上）。
    """
    user_id = _current_user_id()
    payload = parse_query(AgentFeedbackWithdrawQuery)
    with database.user_session() as db:
        withdrawn = agent_feedback.withdraw(db, user_id=user_id, message_id=payload.message_id)
    data = {'message_id': payload.message_id, 'withdrawn': withdrawn}
    return jsonify({'data': data, 'message': 'ok'})
