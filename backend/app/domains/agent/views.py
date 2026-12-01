# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/9/26
# File : views.py
"""账本精灵对话端点（#1121 S1；S2 起服务端权威会话）.

路由：POST /api/agent/chat/（尾斜杠；不在 check_api_conventions 例外清单内）
      GET  /api/agent/sessions/、GET /api/agent/sessions/{session_id}/（#1719 历史栏读路径）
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
from flask import g, jsonify, request
from loguru import logger

from app.core import database  # 晚绑定：属性在调用时解析（#1608）
from app.core.auth import get_family_id
from app.core.exceptions import SBException
from app.core.validation import parse_body
from app.domains.agent.schemas import AgentCancelRequest, AgentChatRequest
from app.domains.ledgers.access import visible_ledger_id_set
from app.services.ai_recognizer import cancellation, guards, session_purge, session_store
from app.services.ai_recognizer.agent_loop import run_agent

agent_bp = APIBlueprint('agent', __name__, url_prefix='/api/agent')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


@agent_bp.post('/chat/', strict_slashes=False)
def agent_chat():
    """单轮对话：返回 clarify / result / error 三态（均含 session_id）。

    闸门分工：第 1~3 道（限流 / 熔断 / token 预算）在 assert_available；
    第 4 道（轮次上限）在 run_agent 内按 agent_session.turn_count 计数（S2 落库），
    视图不得再计数，否则重复。会话行经请求级会话加载，提交由 teardown 统一执行（§2.13）。
    """
    user_id = _current_user_id()
    payload = parse_body(AgentChatRequest)
    guards.assert_available(user_id)
    with database.user_session() as db:
        session_row = session_store.load_or_create(
            db,
            session_id=payload.session_id,
            user_id=user_id,
            goal=payload.goal,
            # 首条输入即历史栏标题（只在新建会话时生效，见 session_store 注释）
            first_message=payload.message,
        )
        out = run_agent(
            user_input=payload.message,
            session=session_row,
            # P1：服务端权威上下文，工具参数中的 family_id 只认这里，候选值一律被覆盖。
            # visible_ledger_ids（#3246 / D127）：可见账户集合也由服务端给，带它之后
            # 账户/持仓/汇总类工具才不再只按 family_id 全量取数（D125 已论证 family_id
            # 在有 private 账户时会从「正确作用域」退化成「过宽作用域」）。
            server_ctx={'family_id': get_family_id(), 'visible_ledger_ids': sorted(visible_ledger_id_set(db))},
            # 本轮 id（可选）：带了它，客户端在首轮（还没有 session_id 时）也能定向取消
            turn_id=payload.turn_id,
            # 深度思考档位（D145）：auto / fast / deep，缺省 auto（= 引入前的行为）
            thinking_mode=payload.thinking or 'auto',
        )
    return jsonify({'data': out, 'message': 'ok'})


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
