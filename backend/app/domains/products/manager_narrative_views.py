# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层生成端点（#4148，契约 §8 第一阶段）。

独立蓝图、单独文件：``products/views.py`` 顶在视图厚度冻结基线上（只减不增）。
视图只做「取参数 → 调 service → 组信封」；提示词、质检、缓存、配额全在
``services/manager/manager_narrative_generate``。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import g, jsonify

from app.core import db_factory as db_f
from app.core.auth import get_family_id
from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_body
from app.domains.products.schemas import ManagerNarrativeRequest
from app.services.entitlements.flask import require_pro_feature
from app.services.manager.manager_narrative_generate import generate_narrative

manager_narrative_bp = APIBlueprint('manager_narrative', __name__, url_prefix='/api/products')


@manager_narrative_bp.post('/manager-narrative/')
@require_pro_feature('manager-deep-analysis')
def manager_narrative_view():
    """生成或命中判断层叙事；QC 不过返回 ``status='degraded'`` 让报告页降级回事实层。"""
    data: ManagerNarrativeRequest = parse_body(ManagerNarrativeRequest)
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    # 两个域各自开会话、**不 join**（跨域守卫）：认定/配额在 user 域、事实与叙事缓存在 market 域。
    with closing(db_f.user_session_factory()()) as user_db, closing(db_f.market_session_factory()()) as market_db:
        result = generate_narrative(
            user_id=user.id,
            family_id=get_family_id(),
            mgr_code=data.mgr_code,
            legs=data.legs,
            audience=data.audience,
            user_db=user_db,
            market_db=market_db,
            refresh=data.refresh,
        )
    return jsonify({'data': result, 'message': 'ok'})
