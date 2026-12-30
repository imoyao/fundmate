# -*- coding: utf-8 -*-
"""类现金（货基 / 逆回购）孤儿流水的**本金**口径（2026-12-02）。

交割单的「发生金额」对买入 = 成交金额 + 手续费、对卖出 = 成交金额 − 手续费。
逆回购按 1000 / 100 元整数倍成交，多出来的几毛钱是手续费；此前写入层把发生金额
直接当本金（真库 GC001 21,000.02 = 21,000.00 + 0.02），于是「在途本金」永远比
交易记录多几毛，回款按它结清后账上仍差这笔钱。
"""

from datetime import date
from decimal import Decimal

from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.position.position_orphan_flows import _create_cash_transfer_transaction


def _ledger(db) -> Ledger:
    ledger = Ledger(name='券商', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.flush()
    return ledger


def _data(ledger, **overrides) -> dict:
    data = {
        'symbol': 'SH204001',
        'name': 'GC001',
        'asset_type': 'reverse_repo',
        'ledger_id': ledger.id,
        'family_id': 1,
        'trade_date': date(2023, 2, 28),
        'confirm_date': date(2023, 2, 28),
        'net_amount': Decimal('21000.02'),
        'fee': Decimal('0.02'),
    }
    data.update(overrides)
    return data


def test_buy_principal_excludes_fee(db):
    """买入本金 = 发生金额 − 手续费；费用另存 fee 列，不再丢弃。"""
    ledger = _ledger(db)

    _create_cash_transfer_transaction(db, _data(ledger), 'buy')

    txn = db.query(Transaction).one()
    assert txn.amount == 2100000, '本金必须是 21,000.00，不是发生金额 21,000.02'
    assert txn.fee == 2
    assert txn.asset_type == 'reverse_repo'
    assert txn.position_id is None


def test_sell_principal_adds_fee_back(db):
    """卖出本金 = 发生金额 + 手续费（发生金额已被券商扣过费）。"""
    ledger = _ledger(db)

    _create_cash_transfer_transaction(
        db,
        _data(ledger, net_amount=Decimal('59999.70'), fee=Decimal('0.30')),
        'sell',
    )

    txn = db.query(Transaction).one()
    assert txn.amount == 6000000
    assert txn.fee == 30


def test_fee_larger_than_net_falls_back_to_net(db):
    """费用大于发生额是脏数据：退回发生额，不造负数本金。"""
    ledger = _ledger(db)

    _create_cash_transfer_transaction(
        db,
        _data(ledger, net_amount=Decimal('0.01'), fee=Decimal('1.00')),
        'buy',
    )

    txn = db.query(Transaction).one()
    assert txn.amount == 1
    assert txn.fee == 0
