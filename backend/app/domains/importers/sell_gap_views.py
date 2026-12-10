# -*- coding: utf-8 -*-
"""卖出前兜底检查（D152 第 4 点）：只看不写，回答「要不要问用户一句」。

判据与实现全在 :mod:`app.services.common.sell_gap_guard`；本文件只做 HTTP 编排与可见性收口。
放在导入域下是因为**孤儿卖出只在导入路径产生**（手动卖出必须选已有持仓，
`prepare_sell` 直接拒绝不存在的持仓），所以兜底只能挂在这条链路提交之前。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.domains.ledgers.access import visible_ledger_id_set
from app.services.common.sell_gap_guard import evaluate_sell_gaps

bp = APIBlueprint('importers_sell_gap', __name__, url_prefix='/api/importers')


@bp.post('/sell-gap/', strict_slashes=False)
def check_sell_gap():
    """``POST {rows: [...]}`` → ``{data: {proposals: [...], as_of}}``。

    只读端点：不写库、不改持仓。``proposals`` 非空时前端才弹确认框；确认后由前端
    调**真实转托管接口**补两腿，再提交导入——本端点不代劳写库。
    """
    body = request.get_json(silent=True) or {}
    rows = body.get('rows') if isinstance(body, dict) else None
    if not rows:
        abort(400, '请提供待检查的交易行')

    with get_db() as db:
        result = evaluate_sell_gaps(
            db,
            get_family_id(),
            rows,
            visible_ledger_ids=visible_ledger_id_set(db),
        )
        return jsonify({'data': result, 'message': 'ok'})
