# -*- coding: utf-8 -*-
"""指数衍生信号 / ETF 跟踪偏离只读接口（#1944 第 1、2、4 项）。

独立蓝图 + 单独文件：``products/views.py`` 已顶在视图厚度基线上（只减不增），
新端点走「新增视图文件」通道（与 ``fund_diagnosis_views`` / ``index_catalog_views`` 同款）。
视图只做「取参数 → 调 service → 组信封」；口径全部在 services 层：
``services/index/index_signals_service`` / ``services/etf/etf_tracking_service``。

两个端点都**只读、零写入、不新增抓取链路**：按需抓 + TTL 缓存 + 不入库
（与 ``/api/products/index-returns/`` 同一数据策略）。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify

from app.core import db_factory as db_f
from app.core.validation import parse_query
from app.domains.products.schemas import IndexProfileRequest
from app.services.etf.etf_tracking_service import build_etf_tracking
from app.services.index.index_signals_service import build_index_signals

index_signals_bp = APIBlueprint('products_index_signals', __name__, url_prefix='/api/products')


@index_signals_bp.get('/index-signals/')
def index_signals():
    """指数衍生信号：ERP 股债性价比 + 估值分位定投回测 + 回撤位置（#1944）。

    - ``erp``：``1/PE − 10 年期中债国债``，月频对齐，近 5 年分位（样本 < 12 点不可用）；
    - ``dca_backtest``：估值分位档位倍数定投 vs 每月等额定投（扩展窗口分位，防未来函数）；
    - ``drawdown_position``：最新点位距近 1 年最高点的距离（客观事实，不判断该不该卖）。

    名录未命中 404；缺数逐块 ``available=false`` + ``reason``（不补 0）；
    固定带「客观参考，非投资建议」。请求路径按需抓外部源（10Y 国债 / 指数日线），
    均带 TTL 缓存。
    """
    query: IndexProfileRequest = parse_query(IndexProfileRequest)
    symbol = query.symbol
    with closing(db_f.market_session_factory()()) as db:
        try:
            data = build_index_signals(db, symbol)
        except ValueError as e:
            abort(400, str(e))
    if data is None:
        abort(404, f'指数不存在：{symbol}')
    return jsonify({'data': data, 'message': 'ok'})


@index_signals_bp.get('/etf-tracking/')
def etf_tracking():
    """ETF 跟踪偏离三层拆解 + 折溢价率（#1944 第 2 项）。

    ``tracking``：场内价偏离 = 费率拖累 + 残差 + 折溢价扰动（三层可加，共同交易日
    ≥60 天）；``premium``：场内价 / 净值 − 1。无指数↔ETF 关联记录时整块
    ``available=false`` + ``reason``（关联关系按名称匹配建立，覆盖率约 66.4%）。
    """
    query: IndexProfileRequest = parse_query(IndexProfileRequest)
    etf_code = query.symbol
    with closing(db_f.market_session_factory()()) as db:
        try:
            data = build_etf_tracking(db, etf_code)
        except ValueError as e:
            abort(400, str(e))
    return jsonify({'data': data, 'message': 'ok'})
