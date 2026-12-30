# -*- coding: utf-8 -*-
"""转股候选扫描与「不是转股」忽略（#3644）的回归网（临时库，不连真库 invest.db）。

钉住四件事：
1. **候选只由判据产出**：福蓉那一对（面值守恒通过）出现在候选里，晶能那一对
   （面值差 27%，是双向套利）不出现 —— 扫描不另算容差，直接复用 `plan_carryover`；
2. **不点确认就零写入**：只调 `list_visible_candidates` 时 `transactions` 金额、
   `link_group_id`、`adjustment_logs`、`bond_conversion_ignores` 全无变化；
3. **忽略幂等且可撤销**：同一对重复忽略返回 `created=False`，撤销后候选重新出现；
4. **确认后候选消失**：`apply_carryover` 落成组标记 ⇒ 扫描不再产出该对（不会重复提示）。
"""

from datetime import datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog, BondConversionIgnore
from app.domains.transactions.models import Transaction
from app.services.bond import bond_conversion_candidates as cand
from app.services.bond import bond_conversion_carryover as carry

_FAMILY = 1
_DAY = datetime(2026, 1, 26, 9, 0, 0)


@pytest.fixture
def ledger(db):
    lg = Ledger(name='113672-转股账本', ledger_type='bank', family_id=_FAMILY)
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


def _txn(db, ledger_id, position_id, *, txn_type, symbol, price_yuan, amount_cents, shares, day=_DAY, realized=0):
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
        realized_pnl=realized,
        status='success',
        trade_date=day,
        confirm_date=day,
        created_at=_DAY,
    )
    db.add(t)
    db.flush()
    return t


def _furong(db, ledger_id):
    """真库实测形态：债 130 张转出（金额取最后交易日收盘）+ 股 1,591 股按转股价 8.17 入账。"""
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
    return bond, stock


def _jingneng(db, ledger_id):
    """卖债 ¥6,250 + 买正股 ¥6,350，但债面值只有 ¥5,000 —— 双向套利，不是转股。"""
    bond_pos = _position(db, ledger_id, 'SH118034', name='晶能转债', asset_type='bond', avg_yuan=123.95)
    stock_pos = _position(db, ledger_id, 'SH688223', name='晶科能源', asset_type='stock', avg_yuan=6.35)
    bond = _txn(
        db,
        ledger_id,
        bond_pos.id,
        txn_type='withdraw',
        symbol='SH118034',
        price_yuan=125.0,
        amount_cents=625000,
        shares=50,
    )
    stock = _txn(
        db,
        ledger_id,
        stock_pos.id,
        txn_type='deposit',
        symbol='SH688223',
        price_yuan=6.35,
        amount_cents=635000,
        shares=1000,
    )
    return bond, stock


def test_scan_finds_furong_and_names(db, ledger):
    bond, stock = _furong(db, ledger.id)
    _jingneng(db, ledger.id)

    candidates = cand.scan_candidates(db, _FAMILY)

    assert [c['pair_key'] for c in candidates] == [cand.pair_key(bond.id, stock.id)]
    only = candidates[0]
    assert only['applicable'] is True
    assert only['bond_symbol'] == 'SH113672' and only['stock_symbol'] == 'SH603327'
    assert only['bond_name'] == '福蓉转债' and only['stock_name'] == '福蓉科技'
    assert only['ledger_id'] == ledger.id
    # 结转后的数字与 #3607 的口径一致（判据只有一份，扫描不另算）
    assert only['bond_book_cost_cents'] == 1896404
    assert only['fractional_cash_cents'] == 153


def test_scan_is_read_only(db, ledger):
    bond, stock = _furong(db, ledger.id)
    before = (bond.amount, stock.amount, bond.link_group_id, stock.link_group_id)

    cand.list_visible_candidates(db, _FAMILY)

    assert (bond.amount, stock.amount, bond.link_group_id, stock.link_group_id) == before
    assert db.query(AdjustmentLog).count() == 0
    assert db.query(BondConversionIgnore).count() == 0


def test_ignore_hides_pair_and_is_idempotent(db, ledger):
    bond, stock = _furong(db, ledger.id)

    first = cand.ignore_pair(db, _FAMILY, bond.id, stock.id, reason='这是跨券商划转')
    second = cand.ignore_pair(db, _FAMILY, bond.id, stock.id)

    assert first['created'] is True
    assert second['created'] is False and second['id'] == first['id']
    assert db.query(BondConversionIgnore).count() == 1
    assert cand.list_visible_candidates(db, _FAMILY) == []
    # 已忽略清单能解释「当初忽略的是什么」（快照来自当时的扫描结果）
    ignored = cand.list_ignores(db, _FAMILY)
    assert ignored[0]['bond_name'] == '福蓉转债'
    assert ignored[0]['reason'] == '这是跨券商划转'


def test_undo_ignore_restores_candidate(db, ledger):
    bond, stock = _furong(db, ledger.id)
    record = cand.ignore_pair(db, _FAMILY, bond.id, stock.id)
    assert cand.list_visible_candidates(db, _FAMILY) == []

    assert cand.undo_ignore_by_id(db, _FAMILY, record['id']) is True
    assert cand.undo_ignore_by_id(db, _FAMILY, record['id']) is False  # 幂等
    assert len(cand.list_visible_candidates(db, _FAMILY)) == 1


def test_apply_removes_candidate(db, ledger):
    bond, stock = _furong(db, ledger.id)
    assert len(cand.list_visible_candidates(db, _FAMILY)) == 1

    carry.apply_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)

    assert cand.list_visible_candidates(db, _FAMILY) == [], '成组后不该再提示同一对'


def test_ignore_limit_is_enforced(db, ledger, monkeypatch):
    bond, stock = _furong(db, ledger.id)
    monkeypatch.setattr(cand, 'MAX_IGNORES_PER_FAMILY', 0)
    with pytest.raises(ValueError, match='上限'):
        cand.ignore_pair(db, _FAMILY, bond.id, stock.id)
