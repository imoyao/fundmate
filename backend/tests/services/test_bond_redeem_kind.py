# -*- coding: utf-8 -*-
"""M29/P2：债券兑付子类型（到期/强赎/回售）落库与操作标注。"""

import json
from datetime import date

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.position.position_bond_command import resolve_redeem_intent
from app.services.position.position_service import PositionService

_FAMILY = 1


@pytest.fixture
def bond_position(db):
    ledger = Ledger(name='兑付子类型账本', ledger_type='stock', family_id=_FAMILY)
    db.add(ledger)
    db.flush()
    pos = Position(
        family_id=_FAMILY,
        ledger_id=ledger.id,
        symbol='SH113672',
        name='福蓉转债',
        asset_type='bond',
        quantity=Money.shares_to_min_unit(10),
        avg_price=Money.yuan_to_price_units(100),
        current_price=Money.yuan_to_price_units(100),
        account_name='测试账户',
    )
    db.add(pos)
    db.commit()
    return pos


def _data(pos, **over):
    base = {
        'position_id': pos.id,
        'family_id': _FAMILY,
        'symbol': pos.symbol,
        'type': 'bond',
        'quantity': 10,
        'net_amount': 1050,
        'avg_price': 0,
        'trade_date': date(2026, 1, 26),
        'confirm_date': date(2026, 1, 26),
        'source': 'manual',
        'redeem_kind': 'force_redeem',
    }
    base.update(over)
    return base


@pytest.mark.parametrize('kind', ['maturity', 'force_redeem', 'put'])
def test_redeem_kind_persists_in_extra_and_annotates(db, bond_position, kind):
    PositionService.process_bond_redeem(db, _data(bond_position, redeem_kind=kind))
    db.commit()
    txn = db.query(Transaction).filter_by(txn_type='bond_redeem', symbol='SH113672').one()
    assert json.loads(txn.extra)['redeem_kind'] == kind
    assert txn.operation_code == 'bond_redeem'
    assert txn.operation_origin == 'manual'
    assert txn.operation_status == 'confirmed'
    assert txn.operation_rule == 'bond_redeem.kind_v1'
    assert json.loads(txn.operation_evidence)['redeem_kind'] == kind


def test_invalid_redeem_kind_rejected(db, bond_position):
    with pytest.raises(ValueError, match='redeem_kind'):
        resolve_redeem_intent(db, _data(bond_position, redeem_kind='whatever'))


def test_missing_redeem_kind_stays_null_for_old_imports(db, bond_position):
    PositionService.process_bond_redeem(db, _data(bond_position, redeem_kind=None))
    db.commit()
    txn = db.query(Transaction).filter_by(txn_type='bond_redeem', symbol='SH113672').one()
    assert txn.extra is None
    assert txn.operation_rule is None
    assert txn.operation_code == 'bond_redeem'
