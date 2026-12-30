# -*- coding: utf-8 -*-
"""自选体检只读接口（#3724）。

独立蓝图、单独文件：`products/views.py` 已顶到视图厚度基线上限，新端点必须走
「新增视图文件」通道。视图只做「查登录家庭 → 读用户域 symbol → 调 service →
组信封」；体检口径全部在 `services/fund/fund_checkup.py`。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date

from apiflask import APIBlueprint
from flask import g, jsonify, request

from app.core import db_factory as db_f
from app.core.auth import get_family_id
from app.services.fund.fund_checkup import (
    build_checkup,
    holdings_by_fund,
    investment_total_market_value,
)
from app.services.fund.fund_risk_ranking import user_flags_for_codes

fund_checkup_bp = APIBlueprint('fund_checkup', __name__, url_prefix='/api/products')


@fund_checkup_bp.get('/fund-checkup/')
def fund_checkup():
    """当前家庭持仓/自选基金的客观体检卡（只读、零外部请求）。

    query 参数 ``symbols`` 可选（逗号分隔的基金代码）；不传则取当前家庭的全部
    持仓 ∪ 自选。未登录时返回空列表与诚实空态，不抛 401。
    """
    today = date.today()
    explicit = [item.strip() for item in (request.args.get('symbols') or '').split(',') if item.strip()]
    holdings = None
    if explicit:
        # 显式 symbols 查询是「只看这些码的体检事实」，不承诺持仓归属
        holding, watchlist = [], explicit
    elif hasattr(g, 'current_user'):
        family_id = get_family_id()
        with closing(db_f.user_session_factory()()) as user_db:
            holding, watchlist = user_flags_for_codes(user_db, family_id=family_id)
            # 权重 / 浮亏拖累的分母：与自选页占比同源（投资理财大类总市值）。
            investment_total_mv = investment_total_market_value(user_db, family_id)
            holdings = holdings_by_fund(
                user_db,
                family_id=family_id,
                today=today,
                investment_total_mv=investment_total_mv,
            )
    else:
        holding, watchlist = [], []

    with closing(db_f.market_session_factory()()) as market_db:
        data = build_checkup(
            market_db,
            holding=sorted(holding),
            watchlist=sorted(watchlist),
            holdings=holdings,
            today=today,
        )
    return jsonify({'data': data, 'message': 'ok'})
