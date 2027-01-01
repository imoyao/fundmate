# -*- coding: utf-8 -*-
"""M29/P2：手动可转债转股（债→正股联动、账面价值结转、操作标注）。"""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.bond import bond_conversion_manual as manual

_FAMILY = 1
_DAY = date(2026, 1, 26)


@pytest.fixture
def bond_position(db):
    ledger = Ledger(name='手动转股账本', ledger_type='stock', family_id=_FAMILY)
    db.add(ledger)
    db.flush()
    pos = Position(
        family_id=_FAMILY,
        ledger_id=ledger.id,
        symbol='SH113672',
        name='福蓉转债',
        market='CN_A',
        asset_type='bond',
        quantity=Money.shares_to_min_unit(130),
        avg_price=Money.yuan_to_price_units(145.8772),
        current_price=Money.yuan_to_price_units(136.554),
        account_name='测试账户',
    )
    db.add(pos)
    db.flush()
    db.add(
        Transaction(
            family_id=_FAMILY,
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            symbol=pos.symbol,
            asset_type='bond',
            txn_type='buy',
            quantity=pos.quantity,
            price=pos.avg_price,
            amount=Money.multiply_price_quantity(pos.avg_price, pos.quantity),
            status='success',
            trade_date=date(2025, 12, 15),
            confirm_date=date(2025, 12, 15),
        )
    )
    db.commit()
    return pos


def _terms(monkeypatch, **over):
    base = {'stock_symbol': 'SH603327', 'stock_name': '福蓉科技', 'convert_price': Decimal('8.17')}
    base.update(over)
    monkeypatch.setattr(manual, '_load_terms', lambda _sym: SimpleNamespace(**base))


def _payload(pos, **over):
    base = {
        'position_id': pos.id,
        'quantity': 130,
        'trade_date': _DAY.isoformat(),
        'confirm_date': _DAY.isoformat(),
    }
    base.update(over)
    return base


def test_manual_convert_creates_paired_legs_and_carryover(db, bond_position, monkeypatch):
    _terms(monkeypatch)
    stock_pos = manual.create_manual_conversion(db, _FAMILY, _payload(bond_position))
    db.commit()
    db.refresh(bond_position)
    db.refresh(stock_pos)

    assert stock_pos.symbol == 'SH603327'
    assert stock_pos.name == '福蓉科技'
    assert stock_pos.quantity == Money.shares_to_min_unit(1591)
    assert stock_pos.avg_price == Money.yuan_to_price_units(Decimal('18962.51') / Decimal('1591'))
    assert bond_position.quantity == 0
    assert bond_position.ownership_status == 'cleared'

    rows = (
        db.query(Transaction)
        .filter(
            Transaction.ledger_id == bond_position.ledger_id,
            Transaction.txn_type.in_(('withdraw', 'deposit')),
        )
        .order_by(Transaction.id)
        .all()
    )
    assert len(rows) == 2
    bond_txn = next(r for r in rows if r.symbol == 'SH113672')
    stock_txn = next(r for r in rows if r.symbol == 'SH603327')
    assert (bond_txn.txn_type, bond_txn.quantity, bond_txn.amount) == ('withdraw', 1300000, 1896404)
    assert (stock_txn.txn_type, stock_txn.quantity, stock_txn.amount) == ('deposit', 15910000, 1896251)
    assert bond_txn.link_group_id and bond_txn.link_group_id == stock_txn.link_group_id
    for txn in (bond_txn, stock_txn):
        assert txn.operation_code == 'bond_convert'
        assert txn.operation_origin == 'manual'
        assert txn.operation_status == 'confirmed'
        assert txn.operation_rule == 'bond_convert.manual_v1'
        evidence = json.loads(txn.operation_evidence)
        assert evidence['convert_price'] == 8.17
        assert evidence['fractional_cash_cents'] == 153
    assert json.loads(bond_txn.extra)['conversion']['accounting'] == 'book_value_carryover'


def test_manual_convert_rejects_missing_price_or_target(db, bond_position, monkeypatch):
    monkeypatch.setattr(manual, '_load_terms', lambda _sym: None)
    with pytest.raises(ValueError, match='正股代码'):
        manual.create_manual_conversion(db, _FAMILY, _payload(bond_position))
    with pytest.raises(ValueError, match='转股价'):
        manual.create_manual_conversion(db, _FAMILY, _payload(bond_position, target_symbol='603327'))


def test_manual_partial_convert_keeps_remaining_bond_shares(db, bond_position, monkeypatch):
    _terms(monkeypatch)
    stock_pos = manual.create_manual_conversion(db, _FAMILY, _payload(bond_position, quantity=10))
    db.commit()
    db.refresh(bond_position)
    db.refresh(stock_pos)
    assert bond_position.quantity == Money.shares_to_min_unit(120)
    assert bond_position.ownership_status != 'cleared'
    assert stock_pos.quantity == Money.shares_to_min_unit(122)  # 10*100/8.17=122.39 → floor 122
