# -*- coding: utf-8 -*-
"""经理深度报告单文件 HTML 导出端点（#4154，设计稿 §4）。

独立蓝图、单独文件：``products/views.py`` 顶在视图厚度冻结基线上（只减不增）。
视图只做「取参数 → 调 service → 组响应信封」，事实取数、缓存、配额与渲染全在
``services/manager/manager_report_html``。
"""

from __future__ import annotations

import re
from contextlib import closing

from apiflask import APIBlueprint
from flask import Response, abort, g

from app.core import db_factory as db_f
from app.core.auth import get_family_id
from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_query
from app.domains.products.schemas import ManagerReportHtmlQuery
from app.services.entitlements_flask import require_pro_feature
from app.services.manager import manager_decision_card_access, manager_narrative
from app.services.manager.manager_report_html import build_manager_report_html_parts
from app.services.manager.manager_report_snapshot import save_snapshot

manager_report_html_bp = APIBlueprint('manager_report_html', __name__, url_prefix='/api/products')


@manager_report_html_bp.get('/manager-report-html/')
@require_pro_feature('manager-deep-analysis')
def manager_report_html_view():
    """导出零外链单文件 HTML；同一文件经 `@media print` 派生 PDF 定稿。"""
    query: ManagerReportHtmlQuery = parse_query(ManagerReportHtmlQuery)
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    if query.audience not in manager_narrative.AUDIENCES:
        raise SBException(
            code=ErrorCode.INVALID_PARAMS.value[0], message=f'未知渲染档位：{query.audience}', status_code=400
        )

    with closing(db_f.user_session_factory()()) as user_db, closing(db_f.market_session_factory()()) as market_db:
        if query.audience == manager_narrative.AUDIENCE_PRIVATE:
            manager_decision_card_access.require_private_access(user_db, int(user.id))
        parts = build_manager_report_html_parts(
            user_db,
            market_db,
            get_family_id(),
            query.mgr_code,
            legs=query.legs,
            audience=query.audience,
        )
        if parts is None:
            abort(404, f'基金经理不存在：{query.mgr_code}')
        html_text = parts['html']
        # 交付即幂等留档（#4168）：同内容哈希复用既有行，历史版本可回看与对比
        save_snapshot(
            user_db,
            user_id=int(user.id),
            family_id=get_family_id(),
            mgr_code=parts['fact'].get('mgr_code') or query.mgr_code,
            legs=query.legs,
            audience=query.audience,
            fact=parts['fact'],
            series=parts['series'],
            narrative=parts['narrative'],
            html_bytes=len(html_text.encode('utf-8')),
        )

    safe_code = re.sub(r'[^A-Za-z0-9_-]', '', query.mgr_code) or 'report'
    disposition = 'inline' if query.inline else f'attachment; filename="manager-report-{safe_code}.html"'
    return Response(
        html_text,
        mimetype='text/html; charset=utf-8',
        headers={'Content-Disposition': disposition},
    )
