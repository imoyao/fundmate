# -*- coding: utf-8 -*-
"""国家队信号订阅 API（独立蓝图）。

端点（一律尾斜杠，见 `docs/spec/conventions.md` §2.2）：
- ``GET /api/nt-signal/subscription/``  读家庭订阅配置（缺行给代码默认值）
- ``PUT /api/nt-signal/subscription/``  全量覆盖订阅配置

视图只做入参校验与编排，配置归一化/取值域校验在 `services/nt_signal/service.py` +
`derive.py`。家庭身份经 `get_family_id()` 注入（需登录，未登录默认家庭 1）。
"""

from apiflask import APIBlueprint
from flask import jsonify

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.validation import parse_body
from app.domains.national_team.signal_schemas import NtSignalSubscriptionUpdate
from app.services.nt_signal import service

nt_signal_bp = APIBlueprint('nt_signal', __name__, url_prefix='/api/nt-signal')


@nt_signal_bp.get('/subscription/')
def get_subscription():
    """读家庭订阅配置（含 `is_customized` 区分默认 / 用户设过）。"""
    with get_db() as db:
        settings = service.get_settings(db, get_family_id())
    return jsonify({'data': settings, 'message': 'ok'})


@nt_signal_bp.put('/subscription/')
def put_subscription():
    """全量覆盖订阅配置。"""
    body = parse_body(NtSignalSubscriptionUpdate)
    with get_db() as db:
        settings = service.update_settings(db, get_family_id(), body.model_dump())
        db.flush()
    return jsonify({'data': settings, 'message': 'ok'})
