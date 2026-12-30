# -*- coding: utf-8 -*-
"""银行理财结清端点（#3407）。

单独一个视图文件的原因：`positions/views.py` 已在视图厚度冻结基线（306 行，
只减不增），新增端点的体积只能放进同域兄弟视图（沿用 `recompute_views.py` /
`transfer_views.py` 的范式）。视图只做 HTTP 编排，校验与落账在
`services/bank/bank_wealth_settle.py`。
"""

from apiflask import APIBlueprint
from flask import jsonify

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.retry import retry_on_db_locked
from app.core.validation import parse_body
from app.domains.positions.schemas import BankWealthSettleRequest
from app.services.bank.bank_wealth_settle import SettleError, settle_bank_wealth, settle_message

bp = APIBlueprint('positions_settle', __name__, url_prefix='/api/positions')


@bp.post('/<int:id>/settle/')
@retry_on_db_locked()
def settle_bank_wealth_position(id: int):
    """银行理财结清（#3407）：本金与收益分成两条流水，持仓 cleared 不删行。"""
    payload = parse_body(BankWealthSettleRequest)
    with get_db() as db:
        try:
            result = settle_bank_wealth(
                db,
                family_id=get_family_id(),
                position_id=id,
                settle_date=payload.settle_date,
                principal_yuan=payload.principal,
                gain_yuan=payload.gain,
            )
        except SettleError as exc:
            return jsonify({'message': exc.message, 'data': None, 'error_code': 1001}), exc.status_code
        db.flush()
        return jsonify({'data': result, 'message': settle_message(result)})
