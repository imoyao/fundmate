# -*- coding: utf-8 -*-
"""P6-3 深度证据复用出口（#4196）：基金详情页「持有人与利润」+ 经理详情页矩阵与代表作自持。

视图只做 HTTP 编排；口径全在 `app.services.product.product_evidence`，与经理深度报告共用同一
真相源。公开只读，不引入买卖口吻，缺失显式 `null + reason`。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core import db_factory as db_f
from app.services.product.product_evidence import build_fund_holder_profit, build_manager_evidence_reuse

fund_evidence_bp = APIBlueprint('fund_evidence', __name__, url_prefix='/api/products')


@fund_evidence_bp.get('/fund-evidence/')
def fund_evidence():
    """基金详情页「持有人与利润」：机构占比趋势、经理自持、盈利投资者占比、加权利润率、规模三分解、费用与换手。"""
    fund_code = (request.args.get('code') or '').strip()
    if not fund_code:
        abort(400, '缺少基金代码 code')
    with closing(db_f.market_session_factory()()) as db:
        data = build_fund_holder_profit(db, fund_code)
    return jsonify({'data': data, 'message': 'ok'})


@fund_evidence_bp.get('/manager-evidence/')
def manager_evidence():
    """经理详情页复用块：在管产品指标矩阵 + 代表作自持；职业生涯时间轴待 P7。"""
    mgr_code = (request.args.get('mgr_code') or '').strip()
    if not mgr_code:
        abort(400, '缺少经理编码 mgr_code')
    with closing(db_f.market_session_factory()()) as db:
        data = build_manager_evidence_reuse(db, mgr_code)
    return jsonify({'data': data, 'message': 'ok'})
