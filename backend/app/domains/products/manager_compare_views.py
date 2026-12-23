# -*- coding: utf-8 -*-
"""基金经理横向对比只读接口（#1945 · #1941 P1）。

独立蓝图、单独文件：``products/views.py`` 已顶在视图厚度基线上，新端点走「新增视图
文件」通道。视图只做「取参数 → 调 service → 组信封」；口径全部在
``services/manager/manager_compare.py``。

一次取 2–4 位经理并排（少于 2 位或多于 4 位 → 400 说明原因，不静默截断）：每位给
身份 / 代表作 / 风格标签 / 风险快照与同类分位 / 风格漂移，另给两两代表作重仓重叠。
不给排序、不给「谁更好」的结论（D112）。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core import db_factory as db_f
from app.services.manager.manager_compare import build_manager_compare

manager_compare_bp = APIBlueprint('manager_compare', __name__, url_prefix='/api/products')


@manager_compare_bp.get('/manager-compare/')
def manager_compare():
    """2–4 位基金经理横向对比（风格 DNA · 代表作业绩风险 · 重仓重叠 · 风格漂移）。

    query 参数：``mgr_codes`` 必填，逗号分隔的 ``mgr_code``（可带 ``MGR_`` 前缀，
    归一在 service 内收口）；人数须在 2–4 之间。

    缺参 → 422；人数不在区间 → 400（带原因）；任一经理不存在 → 404；
    缺数的指标逐项 ``null`` 并给 ``reason``，不补 0、不假装可比。
    """
    raw = request.args.get('mgr_codes')
    if not (raw or '').strip():
        abort(422, '缺少 mgr_codes（逗号分隔的 2–4 位经理编码）')

    with closing(db_f.market_session_factory()()) as db:
        try:
            data = build_manager_compare(db, raw)
        except ValueError as e:
            abort(400, str(e))
        except LookupError as e:
            abort(404, str(e))
    return jsonify({'data': data, 'message': 'ok'})
