# -*- coding: utf-8 -*-
"""手动记账的附加操作（M29/P3）：红利税补扣等无专用命令的操作。

单独成模块（新文件，遵守 NEW_FILE_LIMITS）：position_service / position_orphan_flows
体量基线已冻结（只减不增），新增执行语义放这里，由 dispatch_position_op 一行路由。
"""

from typing import Any, Optional

from app.core.constants import PositionSource
from app.core.money import Money
from app.services.position.position_write_support import _find_position_by_identity
from app.services.transaction import TransactionService

#: 走买入执行器、但 operation_code 记成自身操作码的「配股 / 新股中签」类操作。
BUY_ALIAS_OPS = frozenset({'stock_rights', 'stock_ipo_allot', 'bond_allot'})


def process_manual_tax(db: Any, data: dict) -> Optional[Any]:
    """红利税补扣：记一笔负值扣税流水（不改份额），返回对应持仓（若有）。"""
    raw = data.get('amount')
    if raw is None:
        raw = data.get('dividend_amount')
    if raw is None:
        raw = data.get('avg_price')
    amount = abs(float(raw or 0))
    if amount <= 0:
        raise ValueError('红利税补扣金额必须大于 0')
    position = _find_position_by_identity(db, data, symbol=data.get('symbol', ''))
    TransactionService.create(
        db=db,
        position_id=position.id if position is not None else data.get('position_id'),
        symbol=data.get('symbol'),
        txn_type='dividend_tax',
        trade_date=data.get('trade_date'),
        confirm_date=data.get('confirm_date'),
        asset_type=data.get('asset_type') or data.get('type') or 'stock',
        quantity=0,
        price=0,
        fee=0,
        amount=-Money.yuan_to_cents(amount),
        status='success',
        position_name=data.get('name') or data.get('symbol') or '',
        account_name=data.get('account_name') or '',
        ledger_id=data.get('ledger_id'),
        notes=data.get('notes') or '红利税补扣',
        import_hash=data.get('import_hash'),
        entry_status='orphan',
        family_id=data.get('family_id'),
        source=data.get('source') or PositionSource.MANUAL.value,
        operation_code='dividend_tax',
        operation_origin='manual',
        operation_status='confirmed',
    )
    db.flush()
    return position


__all__ = ['BUY_ALIAS_OPS', 'process_manual_tax']
