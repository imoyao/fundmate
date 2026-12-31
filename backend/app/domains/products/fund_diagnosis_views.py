# -*- coding: utf-8 -*-
"""基金诊断证据卡只读接口（#1942 → 2026-12-23 迁入 Pro 付费框）。

独立蓝图、单独文件：``products/views.py`` 已顶在视图厚度基线，新端点走新增视图
文件通道。视图只做「取参数 → 调 service → 组信封」；口径全部在
``services/fund/fund_diagnosis.py``（费用账在 ``services/fund/fund_fee_ledger.py``）。

路径是 ``/pro-diagnosis/`` 且挂 ``@require_pro_feature('pro-diagnosis')``：
基金体检从详情页公共区块迁进「高级洞察 Pro」框——付费墙必须由后端拦截，
只在 UI 层藏起来等于没有墙（同 #2324 的教训）。
"""

from __future__ import annotations

from contextlib import closing

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core import db_factory as db_f
from app.services.entitlements.flask import require_pro_feature
from app.services.fund.fund_diagnosis import build_fund_diagnosis

fund_diagnosis_bp = APIBlueprint('fund_diagnosis', __name__, url_prefix='/api/products')


@fund_diagnosis_bp.get('/pro-diagnosis/')
@require_pro_feature('pro-diagnosis')
def pro_fund_diagnosis():
    """单只基金诊断证据卡（Pro 权益 ``pro-diagnosis``）：红旗 / 基准偏离三层 / 持有成本账 /
    情景分布 / 风险快照。

    只回客观事实与阈值信号，固定带「客观参考，非投资建议」；基金不存在返 404，
    缺数逐项 ``null``（不补 0）。请求路径零新增外部抓取。
    未开通家庭由 ``@require_pro_feature`` 拦截，回 403 + ``error_code=1007``。
    """
    fund_code = (request.args.get('symbol') or '').strip()
    with closing(db_f.market_session_factory()()) as db:
        try:
            data = build_fund_diagnosis(db, fund_code)
        except ValueError as e:
            abort(400, str(e))
    if data is None:
        abort(404, f'基金不存在：{fund_code}')
    return jsonify({'data': data, 'message': 'ok'})
