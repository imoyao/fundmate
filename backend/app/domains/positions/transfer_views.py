# -*- coding: utf-8 -*-
"""转托管入口（场外 ⇄ 场内份额迁移）。

为什么单独一个模块：``positions/views.py`` 的行数已顶满 ``check_view_thickness.py`` 的
存量基线（只减不增），与 ``recompute_views`` 同一处置方式。

本模块只做 HTTP 编排：入参解析 → 一致性校验 → 调服务 → jsonify。两腿的落库形态、
成本结转、幂等预检全在 ``services.venue_transfer_service``（设计见
``docs/working-notes/venue-transfer-lof-arbitrage-design-2026-12-04.md``）。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.validation import parse_body
from app.domains.ledgers.access import visible_ledger_id_set
from app.domains.positions.schemas import VenueTransferSubmit
from app.services.position.lof_transfer_todo import build_lof_transfer_todos
from app.services.position.venue_transfer_service import VenueTransferService

bp = APIBlueprint('positions_transfer', __name__, url_prefix='/api/positions/')


@bp.get('/transfer-todos/')
def list_transfer_todos():
    """待转托管 / 待卖出两份待办（派生，不落库；设计见
    ``docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md``）。

    派生而非建表：三种状态都能由持仓余额 + 转托管腿 + 证券名录推出，多一个实体
    就多一个会跟账务漂移的真源。判据（含「场内可交易」这道门）全在
    ``services.lof_transfer_todo``，此处只做 HTTP 编排。
    """
    ledger_id = request.args.get('ledger_id', type=int)
    with get_db() as db:
        data = build_lof_transfer_todos(
            db,
            get_family_id(),
            ledger_id=ledger_id,
            visible_ledger_ids=visible_ledger_id_set(db),
        )
    return jsonify({'data': data, 'message': 'ok'})


@bp.post('/<int:id>/transfer/')
def submit_venue_transfer(id: int):
    """把该持仓的份额迁移到另一个交易场所（同一本账内）。

    落库是同一 ``link_group_id`` 下的 ``sell`` + ``buy``（同日同价、零现金流），
    同幂等键重复提交由服务层抛 SBException(1003/409) 经全局处理器收敛。
    """
    body = parse_body(VenueTransferSubmit).model_dump()
    # 路径是持仓身份的唯一来源；请求体带了就必须一致，免得「点 A、存到 B」。
    if body.get('position_id') is not None and int(body['position_id']) != int(id):
        abort(400, '路径与请求体中的持仓 ID 不一致')
    body.pop('position_id', None)
    with get_db() as db:
        data = VenueTransferService.submit_transfer(db, position_id=id, family_id=get_family_id(), **body)
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})
