# -*- coding: utf-8 -*-
"""账外类现金流水管理 API（#4261；只读口径仍是 ``GET /api/summary/cash-like/``）。

本蓝图只做 HTTP 编排：``family_id`` 注入、参数解析、错误信封；业务逻辑全部在
``services/cash/cash_like_flows.py``（#1606 视图层职责边界）。

端点：
    GET    /api/summary/cash-like/flows/              逐笔列表 / 搜索（默认只列未归置）
    POST   /api/summary/cash-like/flows/              补录一笔
    PATCH  /api/summary/cash-like/flows/<id>/         单笔编辑
    DELETE /api/summary/cash-like/flows/<id>/         单笔删除

口径红线：写路径只碰 ``transactions``，不建 positions；已归置流水（#3089
``covered_position_id``）禁止编辑/删除，须先在对账页撤销归置。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.cash import cash_like_flows as svc

bp = APIBlueprint('cash_like', __name__, url_prefix='/api/summary/cash-like')


def _payload() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        return {}
    if not isinstance(data, dict):
        abort(400, description='请求体必须是 JSON 对象')
    return data


def _flag(name: str) -> bool:
    return request.args.get(name, '').lower() in ('1', 'true', 'yes')


def _call(fn, *args):
    """统一错误语义；业务校验失败 rollback，避免半改字段被提交。"""
    family_id = get_family_id()
    with get_db() as db:
        try:
            result = fn(db, family_id, *args)
        except ValueError as e:
            db.rollback()
            abort(400, description=str(e))
        return jsonify({'data': result, 'message': 'ok'})


@bp.get('/flows/')
def list_flows():
    """逐笔账外类现金流水（分页）。``q`` 命中产品名称 / 代码。"""
    args = request.args
    return _call(
        lambda db, fid: svc.list_flows(
            db,
            fid,
            ledger_id=args.get('ledger_id', type=int),
            asset_type=args.get('asset_type') or None,
            q=args.get('q') or None,
            include_covered=_flag('include_covered'),
            page=args.get('page', default=1, type=int),
            per_page=args.get('per_page', default=50, type=int),
        )
    )


@bp.post('/flows/')
def create_flow():
    """补录一笔账外类现金流水（``kind`` 缺省 ``buy``）。"""
    return _call(lambda db, fid: svc.create_flow(db, fid, _payload()))


@bp.patch('/flows/<int:txn_id>/')
def update_flow(txn_id: int):
    """单笔编辑；``trade_date`` 只允许显式手填，留空＝不改。"""
    return _call(lambda db, fid: svc.update_flow(db, fid, txn_id, _payload()))


@bp.delete('/flows/<int:txn_id>/')
def delete_flow(txn_id: int):
    """删除单笔未归置流水。"""
    return _call(lambda db, fid: svc.delete_flow(db, fid, txn_id))
