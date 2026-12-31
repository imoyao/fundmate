# -*- coding: utf-8 -*-
"""产品对比统一只读接口：``GET /api/products/compare/``（#1969）。

独立蓝图、单独文件（``products/views.py`` 已顶在视图厚度基线上，新端点走「新增视图
文件」通道）。视图只做三件事：**取参数 → 校验作用域 → 调 service 组信封**；
品类闸门、人数闸门、块级降级与方向判定全在 ``services/product/product_compare.py``。

query 参数：
- ``type``：``fund`` / ``index`` / ``manager``（必填，品类非法 400）；
- ``symbols``：逗号分隔的 2 个以上标的（基金码 / 指数码 / ``mgr_code``）；
- ``range``：走势区间档，默认 ``1Y``（``1M/3M/6M/1Y/3Y/5Y``）；
- ``ledger_id`` / ``portfolio_id``：互斥可选，仅「我的持有」块使用。

人数越界 → 400（带原因，不静默截断）；某个标的查无此码 → 404。
"""

from __future__ import annotations

import re

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.common.scope import ERR_MUTEX, ensure_portfolio
from app.services.product.product_compare import build_compare, build_compare_trend

compare_bp = APIBlueprint('product_compare', __name__, url_prefix='/api/products')

#: 前端 axios 的 `qs.stringify` 默认把数组序列化成 `symbols[0]=a&symbols[1]=b`；
#: 手工调用则是 `symbols=a,b`。两种都要吃，否则前端传数组时后端会「缺参」——
#: 这类不一致只在真机请求上才暴露（前端 `params: { symbols: string[] }`）。
_SYMBOL_KEY = re.compile(r'^symbols(?:\[\d*\])?$')


def _symbols_arg() -> str:
    """把 `symbols` / `symbols[]` / `symbols[0..N]` 收敛成逗号分隔串（保序、去空）。"""
    parts = [value for key, value in request.args.items(multi=True) if _SYMBOL_KEY.match(key)]
    if not parts:
        return ''
    # 逗号分隔写法也兼容：`symbols=a,b`
    return ','.join(parts)


@compare_bp.get('/compare/')
def product_compare():
    """基金 / 指数 / 基金经理的统一对比（「行 × 列」信封，只呈现事实）。

    出参：``kind`` / ``limits`` / ``basis``（``absolute`` 同类直比绝对值，
    ``percentile`` 跨类只可分位，本页不下发优/接近） / ``columns[]`` / ``trend`` /
    ``blocks[]`` / ``caveats`` / ``sources`` / ``disclaimer``。

    ``blocks[]`` 的 ``layout`` 只有三种：``table``（行 = 指标、列 = 标的）、
    ``matrix``（两两矩阵）、``facts``（文本类事实，不判优劣）。
    行上的 ``verdict[]`` 取值 ``best`` / ``close`` / ``null`` —— 只逐项标，不汇总、不排序。
    """
    kind = (request.args.get('type') or '').strip()
    symbols = _symbols_arg().strip()
    if not kind:
        abort(422, '缺少 type（fund / index / manager）')
    if not symbols:
        abort(422, '缺少 symbols（逗号分隔的标的代码，至少 2 个）')

    family_id = get_family_id()
    with get_db() as db:
        ledger_id = request.args.get('ledger_id', type=int)
        portfolio_id = request.args.get('portfolio_id', type=int)
        try:
            if ledger_id is not None and portfolio_id is not None:
                raise ValueError(ERR_MUTEX)
            if portfolio_id is not None:
                ensure_portfolio(db, family_id, portfolio_id)
            data = build_compare(
                db,
                kind,
                symbols,
                family_id=family_id,
                ledger_id=ledger_id,
                portfolio_id=portfolio_id,
                range_key=request.args.get('range') or '1Y',
            )
        except LookupError as e:
            abort(404, str(e))
        except ValueError as e:
            abort(400, str(e))
    return jsonify({'data': data, 'message': 'ok'})


@compare_bp.get('/compare/trend/')
def product_compare_trend():
    """只重算归一化走势：切区间时前端局部替换 trend，不重建指标表。"""
    kind = (request.args.get('type') or '').strip()
    symbols = _symbols_arg().strip()
    if not kind:
        abort(422, '缺少 type（fund / index / manager）')
    if not symbols:
        abort(422, '缺少 symbols（逗号分隔的标的代码，至少 2 个）')
    with get_db() as db:
        try:
            data = build_compare_trend(db, kind, symbols, range_key=request.args.get('range') or '1Y')
        except LookupError as e:
            abort(404, str(e))
        except ValueError as e:
            abort(400, str(e))
    return jsonify({'data': data, 'message': 'ok'})
