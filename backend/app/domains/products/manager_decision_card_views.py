# -*- coding: utf-8 -*-
"""私人决策卡数据库授权与审核端点（#4157，设计稿 §7）。

授权与付费等级解耦：本蓝图**不挂** `require_pro_feature`，只依赖全局登录鉴权；
审核端点另由 env 审核人白名单守门（fail-closed）。视图只做 HTTP 编排。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import g, jsonify

from app.core import db_factory as db_f
from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_body
from app.domains.products.schemas import ManagerDecisionCardAccessRequest, ManagerDecisionCardReviewRequest
from app.services.manager.manager_decision_card_access import (
    get_access,
    is_reviewer,
    request_access,
    review_access,
)

manager_decision_card_bp = APIBlueprint('manager_decision_card', __name__, url_prefix='/api/products')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    return int(user.id)


@manager_decision_card_bp.get('/manager-decision-card/access/')
def get_manager_decision_card_access_view():
    """查询当前用户的私人决策卡授权状态（仅本人可见）。"""
    user_id = _current_user_id()
    with closing(db_f.user_session_factory()()) as user_db:
        state = get_access(user_db, user_id)
    return jsonify({'data': state, 'message': 'ok'})


@manager_decision_card_bp.post('/manager-decision-card/access/')
def request_manager_decision_card_access_view():
    """提交私人决策卡申请；已授权用户重复提交不会降级。"""
    data: ManagerDecisionCardAccessRequest = parse_body(ManagerDecisionCardAccessRequest)
    user_id = _current_user_id()
    with closing(db_f.user_session_factory()()) as user_db:
        state = request_access(user_db, user_id, data.basis, data.note)
    return jsonify({'data': state, 'message': 'ok'})


@manager_decision_card_bp.post('/manager-decision-card/review/')
def review_manager_decision_card_view():
    """审核人决定 approve / reject / revoke；仅 env 白名单用户可调用。"""
    data: ManagerDecisionCardReviewRequest = parse_body(ManagerDecisionCardReviewRequest)
    actor = _current_user_id()
    if not is_reviewer(actor):
        raise SBException(code=ErrorCode.FORBIDDEN.code, message='审核人未获授权', status_code=403)
    with closing(db_f.user_session_factory()()) as user_db:
        state = review_access(
            user_db,
            target_user_id=data.user_id,
            decision=data.decision,
            actor=actor,
            basis=data.basis,
            note=data.note,
            expires_at=data.expires_at,
        )
    return jsonify({'data': state, 'message': 'ok'})
