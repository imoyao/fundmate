# -*- coding: utf-8 -*-
"""资产操作注册表只读下发（M29/P1）：GET /api/meta/asset-operations/。"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.asset_operations import build_payload

bp = APIBlueprint('meta', __name__, url_prefix='/api/meta')


@bp.get('/asset-operations/')
def get_asset_operations():
    """按 asset_class 可选过滤，供前端数据驱动与调试；数据组装在 asset_operations。"""
    return jsonify({'data': build_payload(asset_class=request.args.get('asset_class') or None), 'message': 'ok'})
