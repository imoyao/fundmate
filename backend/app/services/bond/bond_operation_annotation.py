# -*- coding: utf-8 -*-
"""可转债成组操作（转股/忽略）的流水操作标注（M29/P2）。

把两条腿的 `operation_*` 标注写在一处：自动识别入账 / 人工确认 / 判不是，
避免各调用点各写一份字符串或漏写证据。
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.domains.transactions.models import Transaction

BOND_CONVERT_CODE = 'bond_convert'


def stamp_conversion_annotation(
    db: Session,
    bond_txn_id: int,
    stock_txn_id: int,
    *,
    status: str,
    origin: str = 'auto_detect',
    rule: Optional[str] = None,
    evidence: Optional[Dict[str, Any]] = None,
) -> None:
    """给转股两腿写同一组操作标注（不改流水业务字段）。"""
    payload = json.dumps(evidence, ensure_ascii=False, sort_keys=True) if evidence is not None else None
    for txn_id in (bond_txn_id, stock_txn_id):
        txn = db.query(Transaction).filter_by(id=txn_id).first()
        if txn is None:
            continue
        txn.operation_code = BOND_CONVERT_CODE
        txn.operation_origin = origin
        txn.operation_status = status
        if rule is not None:
            txn.operation_rule = rule
        if payload is not None:
            txn.operation_evidence = payload
    db.flush()


__all__ = ['BOND_CONVERT_CODE', 'stamp_conversion_annotation']
