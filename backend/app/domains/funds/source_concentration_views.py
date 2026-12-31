# -*- coding: utf-8 -*-
"""组合同源集中只读接口（#1943 P0）。

独立蓝图、单独文件（与 ``overlap_views`` 同款理由：既有视图文件已顶在厚度基线）。
视图只做「作用域参数 → 调 service → 组信封」；阈值与覆盖率口径全在
``services/portfolio/portfolio_source_concentration.py``。
"""

from __future__ import annotations

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.common.scope import ERR_MUTEX, ensure_portfolio
from app.services.portfolio.portfolio_source_concentration import build_portfolio_source_concentration


def _scope_args(db, family_id: int) -> tuple[int | None, int | None]:
    """读三级作用域 query 参数并校验归属（与 ``funds/overlap_views`` 同款）。"""
    ledger_id = request.args.get('ledger_id', type=int)
    portfolio_id = request.args.get('portfolio_id', type=int)
    if ledger_id is not None and portfolio_id is not None:
        raise ValueError(ERR_MUTEX)
    if portfolio_id is not None:
        ensure_portfolio(db, family_id, portfolio_id)
    return ledger_id, portfolio_id


source_concentration_bp = APIBlueprint('fund_source_concentration', __name__, url_prefix='/api/funds')


@source_concentration_bp.get('/source-concentration/')
def get_portfolio_source_concentration():
    """组合同源集中（同一基金经理 / 同一管理人合计权重），家庭 / 账户 / 组合三级。

    阈值：经理 >40% 红 / >25% 黄，管理人 >60% 红 / >40% 黄；仅组内基金数 ≥2 时诊断。
    缺数如实披露覆盖率；取数失败返回 ``degraded=true``，前端不得渲染成「集中 0%」。
    """
    try:
        with get_db() as db:
            family_id = get_family_id()
            ledger_id, portfolio_id = _scope_args(db, family_id)
            data = build_portfolio_source_concentration(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
    except ValueError as e:
        return jsonify({'data': {}, 'message': str(e), 'error_code': 1001}), 400
    return jsonify({'data': data, 'message': 'ok'})
