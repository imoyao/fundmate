# -*- coding: utf-8 -*-
"""组合体检的另外两块事实（#1941 原卡顺序）：持有成本 + 组合级风险。

挂在 ``/api/funds/`` 下、与 ``source-concentration`` 同族（同一三级作用域参数）：

- ``GET /api/funds/portfolio-cost/`` —— 组合加权年化费率（bp）与一年费用拖累金额；
- ``GET /api/funds/portfolio-risk/`` —— 组合年化波动率 / 夏普 / VaR 95% / 最大回撤。

单独一个视图文件（既有 ``source_concentration_views.py`` 与 ``views.py`` 都已顶在
「视图只做 HTTP 编排」的厚度基线上，加端点不往里塞）。业务口径全部在
``services/portfolio/portfolio_cost.py`` 与 ``services/analytics/portfolio_risk.py``。
"""

from __future__ import annotations

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.common.scope import ERR_MUTEX, ensure_portfolio
from app.services.portfolio.portfolio_cost import build_portfolio_cost
from app.services.portfolio.portfolio_risk_service import build_portfolio_risk


def _scope_args(db, family_id: int) -> tuple[int | None, int | None]:
    """读三级作用域 query 参数并校验归属（与 ``funds/overlap_views`` 同款）。"""
    ledger_id = request.args.get('ledger_id', type=int)
    portfolio_id = request.args.get('portfolio_id', type=int)
    if ledger_id is not None and portfolio_id is not None:
        raise ValueError(ERR_MUTEX)
    if portfolio_id is not None:
        ensure_portfolio(db, family_id, portfolio_id)
    return ledger_id, portfolio_id


portfolio_checks_bp = APIBlueprint('fund_portfolio_checks', __name__, url_prefix='/api/funds')


@portfolio_checks_bp.get('/portfolio-cost/')
def get_portfolio_cost():
    """组合加权持有成本（家庭 / 账户 / 组合三级）。

    年化费率 = Σ 权重 × 该基金（管理费+托管费+销售服务费）；分母固定为全部基金
    持仓市值、不归一化，缺费率的基金进 ``missing`` 并拉低 ``coverage_pct``。
    """
    try:
        with get_db() as db:
            family_id = get_family_id()
            ledger_id, portfolio_id = _scope_args(db, family_id)
            data = build_portfolio_cost(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
    except ValueError as e:
        return jsonify({'data': {}, 'message': str(e), 'error_code': 1001}), 400
    return jsonify({'data': data, 'message': 'ok'})


@portfolio_checks_bp.get('/portfolio-risk/')
def get_portfolio_risk():
    """组合级风险（家庭 / 账户 / 组合三级，近 1 年窗口）。

    年化波动率 / 夏普 / VaR 95% / 最大回撤；样本不足 60 个日收益时四项为 ``null``
    并带 ``insufficient_reason``——缺数不补 0。
    """
    try:
        with get_db() as db:
            family_id = get_family_id()
            ledger_id, portfolio_id = _scope_args(db, family_id)
            data = build_portfolio_risk(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
    except ValueError as e:
        return jsonify({'data': {}, 'message': str(e), 'error_code': 1001}), 400
    return jsonify({'data': data, 'message': 'ok'})
