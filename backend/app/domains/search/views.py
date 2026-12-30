# -*- coding: utf-8 -*-
"""统一资产聚合搜索端点（#1286）。

前端全局搜索唯一后端入口：自选添加弹窗、探市添加区、未来组合购买记账录入均经
`GET /api/search/assets/?q=` 搜全部品种；Provider 注册表见 app/services/asset/asset_search.py。
`page`（#3817）只切指数源分页（4.2k 条名录、30 条一页），缺省/非法 → 第 1 页。
"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.database import get_db
from app.services.asset.asset_search import search_assets_aggregate

bp = APIBlueprint('search', __name__, url_prefix='/api/search')


@bp.get('/assets/')
def search_assets():
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify({'data': [], 'message': 'ok', 'error_code': 0})
    with get_db() as db:
        results = search_assets_aggregate(db, q, request.args.get('page', type=int) or 1)
    return jsonify({'data': results, 'message': 'ok', 'error_code': 0})
