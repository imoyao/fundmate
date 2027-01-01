# -*- coding: utf-8 -*-
"""基金 1:1 对比只读接口（配置重复抽屉一期，#3702）。

独立蓝图、单独文件（沿用 ``overlap_views.py`` 的理由：``funds/views.py`` 已顶到
视图厚度基线上限，新端点走「新增视图文件」上限 lines ≤ 400）。

视图只做三件事：**取值 → 校验作用域 → 调 service 组信封**。同类可比性、口径
降级、XIRR 过滤全在 ``services/fund/fund_compare.py``，视图里一行业务判断都不该有。
"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.common.scope import ERR_MUTEX, ensure_portfolio
from app.services.fund.fund_compare import compare_funds


def _scope_args(db, family_id: int) -> tuple[int | None, int | None]:
    """读三级作用域 query 参数并校验归属（服务层吞异常降级，校验必须在视图层提前做）。"""
    ledger_id = request.args.get('ledger_id', type=int)
    portfolio_id = request.args.get('portfolio_id', type=int)
    if ledger_id is not None and portfolio_id is not None:
        raise ValueError(ERR_MUTEX)
    if portfolio_id is not None:
        ensure_portfolio(db, family_id, portfolio_id)
    return ledger_id, portfolio_id


fund_compare_bp = APIBlueprint('fund_compare', __name__, url_prefix='/api/funds/compare')


@fund_compare_bp.get('/')
def get_fund_compare():
    """两只基金的 1:1 结构化对比（家庭 / 账户 / 组合三级作用域）。

    query 参数：``fund_code_a`` / ``fund_code_b`` 必填（对应重叠条目的
    ``fund_code_a`` / ``fund_code_b``）；``ledger_id`` / ``portfolio_id`` 互斥可选。

    出参（service 直出，视图不改字段）：

    - ``funds``：两只基金各自的 ``risk``（快照指标，缺失为 ``null``）、
      ``peer_percentiles``（同类分位，样本不足时该指标缺席）、``xirr``；
    - ``same_type`` / ``comparison_basis``：``absolute``（同类，可直比绝对值）
      或 ``percentile``（跨类或类型缺失，只能比同类分位）；
    - ``metrics_pending``：本次派发了后台回填的基金代码（#4303）——非空表示部分
      指标「准备中」，前端可局部轮询，空表示没有在补的；
    - ``scope``：本次口径标签；``caveats``：必须同屏展示的口径声明。

    ``xirr`` 只有 ``xirr_reason is None && cashflow_count > 0`` 才有值，
    否则 ``xirr=None``（前端显「—」，绝不显示 0）。
    """
    code_a = (request.args.get('fund_code_a') or '').strip()
    code_b = (request.args.get('fund_code_b') or '').strip()
    if not code_a or not code_b:
        return jsonify({'data': {}, 'message': '缺少 fund_code_a / fund_code_b', 'error_code': 1001}), 400
    try:
        with get_db() as db:
            ledger_id, portfolio_id = _scope_args(db, get_family_id())
            data = compare_funds(
                db,
                get_family_id(),
                code_a,
                code_b,
                ledger_id=ledger_id,
                portfolio_id=portfolio_id,
            )
    except ValueError as e:
        # scope 参数互斥 / 组合不存在非本家庭（与 overlap 端点同款 400）
        return jsonify({'data': {}, 'message': str(e), 'error_code': 1001}), 400
    return jsonify({'data': data, 'message': 'ok'})
