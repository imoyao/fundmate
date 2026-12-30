# -*- coding: utf-8 -*-
"""基金经理职业生涯收益链与身份候选裁决出口（#4197 PR-2）。

视图只做 HTTP 编排；口径全在 `manager_career_service` 与 PR-1 的
`manager_career_chain` / `manager_identity`，不另写第二套算法。
只读查询公开；身份裁决需登录并写 append-only 审计留痕。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import g, jsonify, request

from app.core import db_factory as db_f
from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_body
from app.domains.products.schemas import ManagerCareerDecisionRequest
from app.services.manager.manager_career_service import (
    DEFAULT_WINDOW,
    WINDOW_YEARS,
    build_manager_career_result,
    decide_identity,
)
from app.services.manager.manager_identity import list_candidates

manager_career_bp = APIBlueprint('manager_career', __name__, url_prefix='/api/products')


def _actor() -> str:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    return str(user.id)


@manager_career_bp.get('/manager-career/')
def get_manager_career_view():
    """经理职业生涯收益链：三档窗口、按段指标、跨公司稳定性与单一基准。"""
    mgr_code = (request.args.get('mgr_code') or '').strip()
    if not mgr_code:
        abort_bad('缺少经理编码 mgr_code')
    window = (request.args.get('window') or DEFAULT_WINDOW).strip()
    if window not in WINDOW_YEARS:
        abort_bad('未知窗口口径')
    include_history = (request.args.get('include_history') or 'true').strip().lower() not in ('0', 'false', 'no')
    with closing(db_f.market_session_factory()()) as db:
        from app.services.manager.manager_evidence_on_demand import (  # noqa: PLC0415
            ensure_identity_maintenance,
            ensure_manager_history,
        )

        ensure_manager_history(db, mgr_code)
        ensure_identity_maintenance(db)
        data = build_manager_career_result(db, mgr_code, window=window, include_history=include_history)
    return jsonify({'data': data, 'message': 'ok'})


@manager_career_bp.get('/manager-career/candidates/')
def get_manager_career_candidates_view():
    """同名身份候选组（只读，默认仅待裁决）。"""
    status = (request.args.get('status') or 'pending').strip() or None
    name = (request.args.get('name') or '').strip() or None
    with closing(db_f.market_session_factory()()) as db:
        data = list_candidates(db, status=status, name=name)
    return jsonify({'data': data, 'message': 'ok'})


def _decide(action: str):
    body: ManagerCareerDecisionRequest = parse_body(ManagerCareerDecisionRequest)
    actor = _actor()
    kwargs = {
        'candidate_id': body.candidate_id,
        'group_key': body.group_key,
        'actor': actor,
        'note': body.note,
    }
    with closing(db_f.market_session_factory()()) as db:
        try:
            data = decide_identity(db, action, **kwargs)
        except ValueError as exc:
            raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=str(exc), status_code=409) from exc
    return jsonify({'data': data, 'message': 'ok'})


@manager_career_bp.post('/manager-career/confirm/')
def confirm_manager_career_view():
    """人工确认一组同名候选属于同一自然人。"""
    return _decide('confirm')


@manager_career_bp.post('/manager-career/reject/')
def reject_manager_career_view():
    """人工否决一组同名候选，并解除已绑定的自然人身份。"""
    return _decide('reject')


def abort_bad(message: str) -> None:
    raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=400)
