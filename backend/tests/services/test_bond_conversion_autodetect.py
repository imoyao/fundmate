# -*- coding: utf-8 -*-
"""M29/P2：可转债转股自动识别分级（高置信自动结转 / 转股价不符留 pending_review）。"""

import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services.bond import bond_conversion_autodetect as auto
from app.services.bond import bond_conversion_candidates as cand

_FAMILY = 1
_DAY = datetime(2026, 1, 26, 9, 0, 0)


@pytest.fixture
def ledger(db):
    lg = Ledger(name='转股自动识别账本', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    return lg


def _position(db, ledger_id, symbol, *, name, asset_type, avg_yuan=0.0, qty_shares=0.0):
    pos = Position(
        family_id=_FAMILY,
        ledger_id=ledger_id,
        symbol=symbol,
        name=name,
        asset_type=asset_type,
        quantity=Money.shares_to_min_unit(qty_shares),
        avg_price=Money.yuan_to_price_units(avg_yuan),
        current_price=Money.yuan_to_price_units(avg_yuan),
    )
    db.add(pos)
    db.flush()
    return pos


def _txn(db, ledger_id, position_id, *, txn_type, symbol, price_yuan, amount_cents, shares, day=_DAY):
    t = Transaction(
        family_id=_FAMILY,
        position_id=position_id,
        ledger_id=ledger_id,
        symbol=symbol,
        asset_type='bond' if txn_type == 'withdraw' else 'stock',
        txn_type=txn_type,
        quantity=Money.shares_to_min_unit(shares),
        price=Money.yuan_to_price_units(price_yuan),
        amount=amount_cents,
        realized_pnl=0,
        status='success',
        trade_date=day,
        confirm_date=day,
        created_at=_DAY,
    )
    db.add(t)
    db.flush()
    return t


def _furong(db, ledger_id):
    bond_pos = _position(db, ledger_id, 'SH113672', name='福蓉转债', asset_type='bond', avg_yuan=145.8772)
    stock_pos = _position(db, ledger_id, 'SH603327', name='福蓉科技', asset_type='stock', avg_yuan=8.17)
    bond = _txn(
        db,
        ledger_id,
        bond_pos.id,
        txn_type='withdraw',
        symbol='SH113672',
        price_yuan=136.554,
        amount_cents=1775202,
        shares=130,
    )
    stock = _txn(
        db,
        ledger_id,
        stock_pos.id,
        txn_type='deposit',
        symbol='SH603327',
        price_yuan=8.17,
        amount_cents=1299847,
        shares=1591,
    )
    db.commit()
    return bond, stock


def _prices(monkeypatch, mapping):
    monkeypatch.setattr(auto, '_load_convert_prices', lambda _symbols: mapping)


def test_high_confidence_auto_applies_and_annotates(db, ledger, monkeypatch):
    _prices(monkeypatch, {'SH113672': Decimal('8.17')})
    bond, stock = _furong(db, ledger.id)

    res = auto.auto_resolve_bond_conversions(db, _FAMILY)

    assert [x['pair_key'] for x in res['applied']] == [cand.pair_key(bond.id, stock.id)]
    assert not res['pending']
    db.refresh(bond)
    db.refresh(stock)
    assert bond.link_group_id and bond.link_group_id == stock.link_group_id
    assert (bond.amount, stock.amount) == (1896404, 1896251)
    for txn in (bond, stock):
        assert txn.operation_code == 'bond_convert'
        assert txn.operation_origin == 'auto_detect'
        assert txn.operation_status == 'auto_applied'
        assert txn.operation_rule == auto.RULE_SHARES
        evidence = json.loads(txn.operation_evidence)
        assert evidence['convert_price'] == 8.17
        assert evidence['expected_stock_quantity'] == pytest.approx(1591.1873, abs=1e-3)
    assert db.query(AdjustmentLog).filter(AdjustmentLog.action == 'bond_conversion_carryover').count() == 1


def test_convert_price_mismatch_leaves_pending_review_without_carryover(db, ledger, monkeypatch):
    _prices(monkeypatch, {'SH113672': Decimal('10.0')})  # 130*100/10=1300 股，与 1591 不符
    bond, stock = _furong(db, ledger.id)

    res = auto.auto_resolve_bond_conversions(db, _FAMILY)

    assert not res['applied'] and len(res['pending']) == 1
    db.refresh(bond)
    db.refresh(stock)
    assert bond.link_group_id is None and stock.link_group_id is None
    assert (bond.amount, stock.amount) == (1775202, 1299847), '待核对不允许改金额'
    for txn in (bond, stock):
        assert txn.operation_code == 'bond_convert'
        assert txn.operation_origin == 'auto_detect'
        assert txn.operation_status == 'pending_review'
        assert txn.operation_rule == auto.RULE_FACE
        assert json.loads(txn.operation_evidence)['reason'].startswith('转股价折算股数与股腿不符')


def test_without_convert_price_falls_back_to_face_rule_high_confidence(db, ledger, monkeypatch):
    _prices(monkeypatch, {})
    bond, stock = _furong(db, ledger.id)

    res = auto.auto_resolve_bond_conversions(db, _FAMILY)

    assert len(res['applied']) == 1
    db.refresh(bond)
    assert bond.operation_rule == auto.RULE_FACE
    assert json.loads(bond.operation_evidence)['convert_price'] is None


def test_ignored_pair_is_skipped(db, ledger, monkeypatch):
    _prices(monkeypatch, {'SH113672': Decimal('8.17')})
    bond, stock = _furong(db, ledger.id)
    cand.ignore_pair(db, _FAMILY, bond.id, stock.id, reason='测试忽略')
    db.commit()

    res = auto.auto_resolve_bond_conversions(db, _FAMILY)

    assert res['skipped_ignored'] == 1
    assert not res['applied'] and not res['pending']


def test_ledger_and_day_filters_narrow_scan(db, ledger, monkeypatch):
    _prices(monkeypatch, {'SH113672': Decimal('8.17')})
    _furong(db, ledger.id)

    assert auto.auto_resolve_bond_conversions(db, _FAMILY, ledger_ids=(99999,))['applied'] == []
    assert auto.auto_resolve_bond_conversions(db, _FAMILY, days={datetime(2026, 1, 27).date()})['applied'] == []
    assert len(auto.auto_resolve_bond_conversions(db, _FAMILY, days={_DAY.date()})['applied']) == 1


def test_outside_transfer_window_stays_pending(db, ledger, monkeypatch):
    _prices(monkeypatch, {'SH113672': Decimal('8.17')})
    monkeypatch.setattr(
        auto,
        '_load_transfer_windows',
        lambda _symbols: {'SH113672': (date(2025, 12, 1), date(2026, 1, 20))},
    )
    bond, stock = _furong(db, ledger.id)  # day 2026-01-26 > 最后转股日 2026-01-20

    res = auto.auto_resolve_bond_conversions(db, _FAMILY)

    assert not res['applied'] and len(res['pending']) == 1
    db.refresh(bond)
    assert bond.operation_status == 'pending_review'
    assert bond.operation_rule == auto.RULE_WINDOW
    evidence = json.loads(bond.operation_evidence)
    assert evidence['transfer_end_date'] == '2026-01-20'
    assert '转股期' in evidence['reason']


def test_second_run_is_idempotent(db, ledger, monkeypatch):
    _prices(monkeypatch, {'SH113672': Decimal('8.17')})
    _furong(db, ledger.id)
    assert len(auto.auto_resolve_bond_conversions(db, _FAMILY)['applied']) == 1
    db.commit()
    second = auto.auto_resolve_bond_conversions(db, _FAMILY)
    assert second == {'applied': [], 'pending': [], 'skipped_ignored': 0}
