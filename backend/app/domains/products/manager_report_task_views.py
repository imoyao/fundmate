# -*- coding: utf-8 -*-
"""经理深度报告异步任务端点（#4150，设计稿 §5）。

请求路径只建/复用任务并立即返回，LLM 调用与就绪通知全在 worker 线程完成；
轮询跨请求读同一行状态。视图只做 HTTP 编排（参数 → service → 信封）。
"""

from __future__ import annotations

from apiflask import APIBlueprint
from flask import g, jsonify

from app.core.auth import get_family_id
from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_body, parse_query
from app.domains.products.schemas import ManagerReportTaskQuery, ManagerReportTaskRequest
from app.services.entitlements.flask import require_pro_feature
from app.services.manager import manager_report_task

manager_report_task_bp = APIBlueprint('manager_report_task', __name__, url_prefix='/api/products')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    return int(user.id)


@manager_report_task_bp.post('/manager-report-tasks/')
@require_pro_feature('manager-deep-analysis')
def create_manager_report_task_view():
    """创建或复用异步报告生成任务，立即返回 ``facts_ready`` 状态。"""
    data: ManagerReportTaskRequest = parse_body(ManagerReportTaskRequest)
    result = manager_report_task.enqueue(
        user_id=_current_user_id(),
        family_id=get_family_id(),
        mgr_code=data.mgr_code,
        legs=data.legs,
        audience=data.audience,
    )
    return jsonify({'data': result, 'message': 'ok'})


@manager_report_task_bp.get('/manager-report-tasks/')
@require_pro_feature('manager-deep-analysis')
def get_manager_report_task_view():
    """轮询任务状态；``task_id`` 优先，否则按 ``mgr_code`` 取最近一次任务。"""
    query: ManagerReportTaskQuery = parse_query(ManagerReportTaskQuery)
    user_id = _current_user_id()
    if query.task_id is not None:
        result = manager_report_task.get_task(query.task_id, user_id)
    elif query.mgr_code:
        result = manager_report_task.latest_task(user_id, query.mgr_code, query.legs)
    else:
        raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message='请提供 task_id 或 mgr_code', status_code=400)
    if result is None:
        raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message='报告任务不存在', status_code=404)
    return jsonify({'data': result, 'message': 'ok'})
