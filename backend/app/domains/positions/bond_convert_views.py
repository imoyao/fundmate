# -*- coding: utf-8 -*-
"""手动可转债转股端点（M29/P2）：POST /api/positions/bond-convert/。"""

from apiflask import APIBlueprint
from flask import jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.services.bond import create_manual_conversion

bp = APIBlueprint('bond_convert', __name__, url_prefix='/api/positions')


@bp.post('/bond-convert/')
def submit_bond_convert():
    """手动转股：选债持仓+张数（可补正股/转股价）→ 债腿转出+股腿转入并账面价值结转。"""
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({'data': None, 'message': '请求体必须是 JSON 对象', 'error_code': 1001}), 400
    family_id = get_family_id()
    with get_db() as db:
        try:
            pos = create_manual_conversion(db, family_id, body)
        except ValueError as e:
            return jsonify({'data': None, 'message': str(e), 'error_code': 1001}), 400
    return jsonify(
        {
            'data': {'id': pos.id, 'symbol': pos.symbol, 'name': pos.name, 'quantity': pos.quantity},
            'message': 'ok',
        }
    )
