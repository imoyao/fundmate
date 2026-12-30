# -*- coding: utf-8 -*-
"""可转债详情页资料端点（#1875）。

为什么**单列一个视图文件**而不塞进 `products/views.py`：那个文件贴着「视图层厚度」
基线（`scripts/check_view_thickness.py`，只减不增），再加端点会被守卫拦下——与
`fund_checkup_views.py` / `index_catalog_views.py` 同一个理由。

组装全部在 ``services/bond/bond_profile``：视图只做入参解析与信封。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify

from app.core import db_factory as db_f
from app.core.validation import parse_query
from app.domains.products.schemas import BondProfileRequest
from app.services.bond.bond_profile import build_bond_profile

bp = APIBlueprint('products_bond_profile', __name__, url_prefix='/api/products')


@bp.get('/bond-profile/')
def bond_profile():
    """可转债资料聚合（#1875 · 详情页「条款与强赎」卡 + 「下修历史」表）：一次取完。

    与同族端点（``fund-profile`` / ``stock-profile`` / ``index-profile``）同一硬规则：
    **一次请求取完**，不要前端拼第二次。

    返回三块：
    - 条款快照（转股价 / 转股价值 / 溢价率 / 强赎状态·计数·触发价·**条款原文** /
      评级 / 到期日 / 规模 / 正股 PB / YTM）——缺项为 ``null``（前端「—」）；
    - ``adjust``：下修历史 ``rows``（**按股东大会日倒序**，无记录为 ``[]``）+ 回填
      ``coverage``（``null`` = 未回填；``no_records`` / ``no_adjust`` = 确无下修；
      ``with_records`` = 有记录；``failed`` = 抓取失败）——把 D68 那条「未回填与
      没下修分不开」的已知限制在这里解开；
    - ``quote``：区间行情统计（与 ``stock-profile`` 同源同口径，60 个交易日）。

    **不下发** ``put_convert_price`` / ``change_pct``：这两列有列无写入源，给出只会
    恒为 ``null``（页面上是一排没有意义的「—」）。

    仅「条款快照不存在」才 404；同步失败/无行情都是 200 + ``null``，由前端降级。
    """
    query: BondProfileRequest = parse_query(BondProfileRequest)
    symbol = query.symbol.strip()
    with closing(db_f.market_session_factory()()) as db:
        try:
            data = build_bond_profile(db, symbol)
        except ValueError as e:
            abort(400, str(e))
    if data is None:
        abort(404, f'可转债不存在：{symbol}')
    return jsonify({'data': data, 'message': 'ok'})
