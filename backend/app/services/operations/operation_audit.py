# -*- coding: utf-8 -*-
"""流水操作标注的只读查询（M29 / P1 排查入口）。

按操作来源 / 状态 / 判据 / 账本筛选带 `operation_*` 标注的流水，输出 evidence。
只读：不写库、不改标注；供 CLI 与排查调用方共用同一份 query。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.domains.transactions.models import Transaction

MAX_LIMIT = 500


def _parse_evidence(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def _serialize(txn: Transaction) -> Dict[str, Any]:
    return {
        'id': txn.id,
        'ledger_id': txn.ledger_id,
        'symbol': txn.symbol,
        'txn_type': txn.txn_type,
        'trade_date': txn.trade_date.isoformat() if txn.trade_date else None,
        'confirm_date': txn.confirm_date.isoformat() if txn.confirm_date else None,
        'quantity': txn.quantity,
        'price': txn.price,
        'amount': txn.amount,
        'operation_code': txn.operation_code,
        'operation_origin': txn.operation_origin,
        'operation_status': txn.operation_status,
        'operation_rule': txn.operation_rule,
        'operation_evidence': _parse_evidence(txn.operation_evidence),
        'source': txn.source,
        'notes': txn.notes,
    }


def query_operation_rows(
    db: Session,
    *,
    ledger_id: Optional[int] = None,
    origin: Optional[str] = None,
    status: Optional[str] = None,
    rule: Optional[str] = None,
    code: Optional[str] = None,
    zero_qty: bool = False,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """列出带操作标注的流水（默认只看有标注的行；无任何标注的存量行不混进来）。

    ``zero_qty=True`` 只看「数量为 0 的买卖流水」（旧零张种子 / 可疑遗留排查，M29/P5）。
    """
    query = db.query(Transaction).filter(
        or_(
            Transaction.operation_code.isnot(None),
            Transaction.operation_origin.isnot(None),
            Transaction.operation_status.isnot(None),
        )
    )
    if ledger_id is not None:
        query = query.filter(Transaction.ledger_id == ledger_id)
    if origin:
        query = query.filter(Transaction.operation_origin == origin)
    if status:
        query = query.filter(Transaction.operation_status == status)
    if rule:
        query = query.filter(Transaction.operation_rule == rule)
    if code:
        query = query.filter(Transaction.operation_code == code)
    if zero_qty:
        query = query.filter(Transaction.quantity == 0, Transaction.txn_type.in_(('buy', 'sell')))
    safe_limit = max(1, min(int(limit or 100), MAX_LIMIT))
    return [_serialize(txn) for txn in query.order_by(Transaction.id.desc()).limit(safe_limit).all()]


__all__ = ['MAX_LIMIT', 'query_operation_rows']
