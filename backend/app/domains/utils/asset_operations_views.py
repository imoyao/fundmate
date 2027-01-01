# -*- coding: utf-8 -*-
"""资产操作注册表只读下发（M29/P1）：GET /api/meta/asset-operations/。"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.operation_catalog import build_catalog_payload

bp = APIBlueprint('meta', __name__, url_prefix='/api/meta')


@bp.get('/asset-operations/')
def get_asset_operations():
    """按 asset_class / ledger_type 可选过滤（M29/P1+P3）；数据组装在 operation_catalog。"""
    payload = build_catalog_payload(
        asset_class=request.args.get('asset_class') or None,
        ledger_type=request.args.get('ledger_type') or None,
    )
    return jsonify({'data': payload, 'message': 'ok'})
