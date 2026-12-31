# -*- coding: utf-8 -*-
"""经理深度报告页的图表序列接口（#4056）。

独立蓝图、单独文件：``products/views.py`` 顶在视图厚度冻结基线上（只减不增），
新端点一律走「新增视图文件」通道。视图只做「取参数 → 调 service → 组信封」；
序列口径全部在 ``services/manager/manager_report.py``。

本端点与 ``manager-deep-analysis`` 是**派生**而非并列关系：结论与判据走那个端点
（有指纹缓存），序列走本端点（不缓存）。分开的理由是缓存键属于**结论口径**
（算法版本 + 窗口 + 各源截止日），把日频序列塞进去会让一条结论膨胀成几百 KB，
而且「今天多了一个净值点」不该让整条结论失效重算。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify

from app.core import db_factory as db_f
from app.core.validation import parse_query
from app.domains.products.schemas import ManagerSeriesRequest
from app.services.entitlements_flask import require_pro_feature
from app.services.manager.manager_report import attach_report_copy, build_report_series

manager_report_bp = APIBlueprint('manager_report', __name__, url_prefix='/api/products')


@manager_report_bp.get('/manager-series/')
@require_pro_feature('manager-deep-analysis')
def manager_series():
    """经理报告页的图表序列：净值与基准累计、回撤曲线、滚动一年超额、分年度。

    付费门禁与深度分析同档（``manager-deep-analysis``）；经理不存在 → 404。
    缺数据项逐项给 ``null`` / 空序列，不补 0、不插值。
    """
    query: ManagerSeriesRequest = parse_query(ManagerSeriesRequest)
    with closing(db_f.market_session_factory()()) as db:
        data = attach_report_copy(db, build_report_series(db, query.mgr_code, legs=query.legs), query.mgr_code)
    if data is None:
        abort(404, f'基金经理不存在：{query.mgr_code}')
    return jsonify({'data': data, 'message': 'ok'})
