# -*- coding: utf-8 -*-
"""产品对比统一只读接口（#1969 · PR #1971 信封）。

独立蓝图 + 单独文件：``products/views.py`` 已顶在视图层体量基线上，新端点走
「新增视图文件」通道（与 ``manager_compare_views`` / ``index_signals_views`` 同款）。
视图只做「取参数 → 调 service → 组信封」，口径全部在 ``services/compare`` 包。

一次取 2–5 个标的（经理 2–4）并排，统一「行 × 列」信封：
``kind / columns / basis / trend / blocks[] / caveats / sources / limits``。
逐项「优 / 接近」由服务端按 ``SORTABLE_METRICS`` 方向表算，不给总分、不排序。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core import db_factory as db_f
from app.services.compare import build_product_compare

product_compare_bp = APIBlueprint('products_compare', __name__, url_prefix='/api/products')


def _symbols_from_query() -> list[str]:
    """收 ``symbols`` 的三种写法：逗号分隔 / 重复参数 / 前端 qs 的 ``symbols[0]``。

    前端 http 层用 ``qs.stringify`` 默认 `arrayFormat: 'indices'`，数组参数会发成
    ``symbols[0]=a&symbols[1]=b``；只认 ``getlist('symbols')`` 会把这种合法请求判 422。
    """
    values = list(request.args.getlist('symbols'))
    values.extend(value for key, value in request.args.items(multi=True) if key.startswith('symbols['))
    return values


@product_compare_bp.get('/compare/')
def product_compare():
    """基金 / 指数 / 基金经理统一对比（行 × 列信封）。

    query 参数：

    - ``type`` 必填：``fund`` / ``index`` / ``manager``；
    - ``symbols`` 必填：逗号分隔（或多值重复参数），人数须在 2–5（经理 2–4）；
    - ``range`` 可选：``1M`` / ``3M`` / ``6M`` / ``1Y`` / ``3Y`` / ``5Y`` / ``ALL``
      （只影响 ``trend`` 的返回窗口，非法值回落 ``1Y``）。

    缺参 → 422；人数不在区间 / 品类非法 → 400（带原因，不静默截断）；
    任一标的不存在 → 404；单块缺数 → 该块 ``reason`` + 逐项 ``null``（不补 0）。
    """
    kind = (request.args.get('type') or '').strip().lower()
    if not kind:
        abort(422, '缺少 type（fund / index / manager）')
    raw_symbols = _symbols_from_query()
    if not any((item or '').strip() for item in raw_symbols):
        abort(422, '缺少 symbols（逗号分隔的 2–5 个标的代码）')

    with closing(db_f.market_session_factory()()) as db:
        try:
            data = build_product_compare(db, kind, raw_symbols, range_key=request.args.get('range'))
        except ValueError as exc:
            abort(400, str(exc))
        except LookupError as exc:
            abort(404, str(exc))
    return jsonify({'data': data, 'message': 'ok'})
