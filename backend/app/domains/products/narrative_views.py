# -*- coding: utf-8 -*-
"""产品页「页内解读」端点（#1356，2026-12-27 用户拍板）。

POST /api/products/narrative/：按需生成一段只依据本页客观数据的跨区块关联解读。

- 独立蓝图、单独文件：``products/views.py`` 已顶在视图厚度基线，新端点走新增视图
  文件通道（同 ``fund_diagnosis_views`` 等）。
- 鉴权：非白名单接口，需登录；与账本精灵**共用同一套 ``user_llm_scope`` 大模型额度**
  （BYOK 优先、未配置走系统试用额度，BYOK 失败 fail-loud 不静默回落）。
- 输出固定带「AI 生成 · 待核对」徽标与口径版本，只做页内关联、不预测/归因/买卖方向；
  结果不落任何客观数据表，纯按需返回。

请求：{"symbol": "...", "asset_type": "fund|stock|index|etf"}
响应：{"data": {label, caliber_version, as_of, content, blocks, available_sections, has_facts}, "message": "ok"}
"""

from __future__ import annotations

from apiflask import APIBlueprint
from flask import g, jsonify

from app.core.exceptions import ErrorCode, SBException
from app.core.validation import parse_body
from app.domains.products.schemas import ProductNarrativeRequest
from app.services.ai_recognizer import llm_user_scope, thinking
from app.services.product.product_narrative import (
    build_page_facts_from_factory,
    run_page_narrative,
)

product_narrative_bp = APIBlueprint('product_narrative', __name__, url_prefix='/api/products')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=ErrorCode.UNAUTHORIZED.code, message='未授权，请先登录', status_code=401)
    return user.id


@product_narrative_bp.post('/narrative/')
def product_narrative():
    """按需生成本页解读：与账本精灵共用大模型额度，只做页内关联解读。"""
    _current_user_id()
    payload: ProductNarrativeRequest = parse_body(ProductNarrativeRequest)
    with llm_user_scope.user_llm_scope(_current_user_id(), allow_text=True):
        facts = build_page_facts_from_factory(payload.symbol, payload.asset_type)
        llm_call = thinking.bind('fast')
        usage: dict = {'tokens': 0}
        out = run_page_narrative(
            llm_call,
            facts=facts,
            usage=usage,
            cancel_check=lambda: False,
        )
    return jsonify({'data': out, 'message': 'ok'})
