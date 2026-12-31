# -*- coding: utf-8 -*-
"""经理深度报告快照回看、上期对比、多版本对照与按需归档 IMA（#4168 / P3）。

独立蓝图（视图只做 HTTP 编排）；所有内容按 ``user_id + family_id`` 严格隔离，
私人档回看仍须过 #4157 数据库授权判定，IMA 归档纯 opt-in 且只写用户自选目标库。
"""

from __future__ import annotations

from contextlib import closing
from typing import Any

from apiflask import APIBlueprint
from flask import Response, g, jsonify

from app.core import db_factory as db_f
from app.core.auth import get_family_id
from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_body, parse_query
from app.domains.products.schemas import (
    ManagerReportArchiveImaRequest,
    ManagerReportCompareQuery,
    ManagerReportSnapshotHtmlQuery,
    ManagerReportSnapshotQuery,
)
from app.services.entitlements.flask import require_pro_feature
from app.services.manager import (
    manager_decision_card_access,
    manager_report_archive,
    manager_report_snapshot,
)
from app.services.research import ima_client

manager_report_snapshot_bp = APIBlueprint('manager_report_snapshot', __name__, url_prefix='/api/products')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    return int(user.id)


def _assert_private_allowed(user_db: Any, user_id: int, audience: str) -> None:
    if audience == 'private':
        manager_decision_card_access.require_private_access(user_db, user_id)


def _call_ima(fn):
    try:
        return fn()
    except ima_client.ImaError as exc:
        raise SBException(
            code=ErrorCode.INVALID_PARAMS.value[0],
            message=exc.message,
            status_code=exc.status_code,
        ) from exc


@manager_report_snapshot_bp.get('/manager-report-snapshots/')
@require_pro_feature('manager-deep-analysis')
def list_manager_report_snapshots_view():
    """历史版本列表（新→旧），支持按经理 / 腿 / 档位 / 提示词版本过滤。"""
    query: ManagerReportSnapshotQuery = parse_query(ManagerReportSnapshotQuery)
    with closing(db_f.user_session_factory()()) as user_db:
        data = manager_report_snapshot.list_snapshots(
            user_db,
            _current_user_id(),
            get_family_id(),
            mgr_code=query.mgr_code,
            legs=query.legs,
            audience=query.audience,
            prompt_version=query.prompt_version,
        )
    return jsonify({'data': data, 'message': 'ok'})


@manager_report_snapshot_bp.get('/manager-report-snapshots/versions/')
@require_pro_feature('manager-deep-analysis')
def manager_report_versions_view():
    """同一经理的多模型 / 多版本对照入口，按 prompt_version 分组。"""
    query: ManagerReportSnapshotQuery = parse_query(ManagerReportSnapshotQuery)
    with closing(db_f.user_session_factory()()) as user_db:
        rows = manager_report_snapshot.list_snapshots(
            user_db,
            _current_user_id(),
            get_family_id(),
            mgr_code=query.mgr_code,
            legs=query.legs,
            audience=query.audience,
        )
    versions: dict = {}
    for row in rows:
        key = row['prompt_version'] or '事实层-only'
        versions.setdefault(key, []).append(row)
    return jsonify({'data': {'versions': versions, 'total': len(rows)}, 'message': 'ok'})


@manager_report_snapshot_bp.get('/manager-report-snapshots/compare/')
@require_pro_feature('manager-deep-analysis')
def compare_manager_report_snapshots_view():
    """并列对比两份快照（不同 prompt_version / 模型来源）。"""
    query: ManagerReportCompareQuery = parse_query(ManagerReportCompareQuery)
    with closing(db_f.user_session_factory()()) as user_db:
        data = manager_report_snapshot.compare_snapshots(user_db, _current_user_id(), query.left_id, query.right_id)
    if not data:
        raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message='快照不存在或无权访问', status_code=404)
    return jsonify({'data': data, 'message': 'ok'})


@manager_report_snapshot_bp.get('/manager-report-snapshots/<int:snapshot_id>/')
@require_pro_feature('manager-deep-analysis')
def get_manager_report_snapshot_view(snapshot_id: int):
    """单份快照详情 + 与上期对比（无上期显式说明「首次生成」）。"""
    user_id = _current_user_id()
    with closing(db_f.user_session_factory()()) as user_db:
        row = manager_report_snapshot.get_snapshot(user_db, user_id, snapshot_id)
        if row is None:
            raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message='快照不存在或无权访问', status_code=404)
        _assert_private_allowed(user_db, user_id, row.audience)
        payload = {
            'snapshot': manager_report_snapshot.snapshot_dict(row),
            'previous_comparison': manager_report_snapshot.compare_with_previous(user_db, user_id, row),
        }
    return jsonify({'data': payload, 'message': 'ok'})


@manager_report_snapshot_bp.get('/manager-report-snapshots/<int:snapshot_id>/html/')
@require_pro_feature('manager-deep-analysis')
def manager_report_snapshot_html_view(snapshot_id: int):
    """按需确定性重渲染历史快照为单文件 HTML。"""
    query: ManagerReportSnapshotHtmlQuery = parse_query(ManagerReportSnapshotHtmlQuery)
    user_id = _current_user_id()
    with closing(db_f.user_session_factory()()) as user_db:
        row = manager_report_snapshot.get_snapshot(user_db, user_id, snapshot_id)
        if row is None:
            raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message='快照不存在或无权访问', status_code=404)
        _assert_private_allowed(user_db, user_id, row.audience)
        html_text = manager_report_snapshot.render_snapshot_html(row)
    disposition = (
        'inline'
        if query.inline
        else (f'attachment; filename="{manager_report_snapshot.safe_filename(row.mgr_code, f"-{row.id}.html")}"')
    )
    return Response(html_text, mimetype='text/html; charset=utf-8', headers={'Content-Disposition': disposition})


@manager_report_snapshot_bp.get('/manager-report-snapshots/<int:snapshot_id>/compare/')
@require_pro_feature('manager-deep-analysis')
def compare_with_previous_snapshot_view(snapshot_id: int):
    """与上期对比：总判断变化、判据跃迁与关键数字差异。"""
    user_id = _current_user_id()
    with closing(db_f.user_session_factory()()) as user_db:
        row = manager_report_snapshot.get_snapshot(user_db, user_id, snapshot_id)
        if row is None:
            raise SBException(code=ErrorCode.INVALID_PARAMS.value[0], message='快照不存在或无权访问', status_code=404)
        _assert_private_allowed(user_db, user_id, row.audience)
        data = manager_report_snapshot.compare_with_previous(user_db, user_id, row)
    return jsonify({'data': data, 'message': 'ok'})


@manager_report_snapshot_bp.post('/manager-report-snapshots/<int:snapshot_id>/archive-ima/')
@require_pro_feature('manager-deep-analysis')
def archive_manager_report_snapshot_ima_view(snapshot_id: int):
    """用户主动勾选后，才把报告快照 Markdown 归档到自选 IMA 目标库。"""
    data: ManagerReportArchiveImaRequest = parse_body(ManagerReportArchiveImaRequest)
    user_id = _current_user_id()
    with closing(db_f.user_session_factory()()) as user_db:
        result = _call_ima(
            lambda: manager_report_archive.archive_snapshot_to_ima(
                user_db, user_id, snapshot_id, sync_opt_in=data.sync_opt_in
            )
        )
    return jsonify({'data': result, 'message': 'ok'})
