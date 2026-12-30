# -*- coding: utf-8 -*-
"""自选同步的 HTTP 入口（S1）：预览 / 应用 / 解除。

**为什么单独成模块**：``domains/watchlist/views.py`` 已被
``scripts/check_view_thickness.py`` 冻结在基线（只减不增），往里加三个端点必然顶破闸门。
本模块只做 HTTP 编排（解析入参 → 调 ``services/watchlist/watchlist_sync`` → 组响应），业务规则一律
留在服务层（视图层职责边界见 ``docs/spec/decisions.md`` 2026-09-19 / #1606）。

口径（与服务层 docstring 同源，勿在此另立）：
- 预览不写库；超容量返回 ``decision=need_selection|limit_reached``，**不写半截**；
- 解除同步默认只停止跟随（数据保留），``purge=true`` 才删，且只删该来源的行。
"""

from apiflask import APIBlueprint
from flask import g, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db

watchlist_import_bp = APIBlueprint('watchlist_import', __name__, url_prefix='/api/watchlist')


def _current_user_id():
    """当前登录用户 id（服务层取上游凭据需要它）；匿名/未注入时为 None。"""
    user = getattr(g, 'current_user', None)
    return getattr(user, 'id', None)


def _error(message: str, code: int, status: int):
    return jsonify({'data': None, 'message': message, 'error_code': code}), status


@watchlist_import_bp.post('/import/<provider>/preview/')
def preview_import(provider):
    """只读预览：上游关注了什么、本地已有哪些、还剩几个名额。"""
    from app.services.watchlist import watchlist_sync as sync  # 函数级导入：避免启动期耦合

    with get_db() as db:
        try:
            data = sync.preview(db, get_family_id(), provider, user_id=_current_user_id())
        except sync.WatchlistSyncError as exc:
            return _error(str(exc), 1001, 400)
    return jsonify({'data': data, 'message': 'ok'})


@watchlist_import_bp.post('/import/<provider>/apply/')
def apply_import(provider):
    """把上游关注写进自选（批量）。body 可选 ``{"codes": [...]}`` 指定子集。"""
    from app.services.watchlist import watchlist_sync as sync

    payload = request.get_json(silent=True) or {}
    selected = payload.get('codes')
    if selected is not None and not (isinstance(selected, list) and all(isinstance(c, str) for c in selected)):
        return _error('codes 必须是字符串数组', 1001, 400)

    with get_db() as db:
        try:
            data = sync.apply(db, get_family_id(), provider, selected=selected, user_id=_current_user_id())
        except sync.WatchlistSyncError as exc:
            return _error(str(exc), 1001, 400)
    if data.get('decision') == 'need_selection':
        return _error('超出自选容量，请先勾选要导入的条目', 1004, 409)
    return jsonify({'data': data, 'message': 'ok'})


@watchlist_import_bp.post('/import/<provider>/detach/')
def detach_import(provider):
    """解除同步：默认只停止跟随（数据保留）；``{"purge": true}`` 才删除该来源的行。"""
    from app.services.watchlist import watchlist_sync as sync

    payload = request.get_json(silent=True) or {}
    purge = payload.get('purge')
    if purge is not None and not isinstance(purge, bool):
        return _error('purge 必须是布尔值', 1001, 400)

    with get_db() as db:
        try:
            data = sync.detach(db, get_family_id(), provider, purge=bool(purge))
        except sync.WatchlistSyncError as exc:
            return _error(str(exc), 1001, 400)
    return jsonify({'data': data, 'message': 'ok'})
