# -*- coding: utf-8 -*-
"""无归属组「核对并挂回」写路径的回归网（临时库，绝不连真库 invest.db）。

钉住三件事：
1. 仅唯一候选能挂：前端给的 candidates 只是提示，服务层现算，多候选 / 目标不一致一律 400；
2. 写入闭环：清 entry_status、按流水重算份额、留 adjustment_logs，且可再次检出防重复；
3. 预览只读，不把「看一眼」变成一次写。
"""

from datetime import datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services import unowned_reattach_service as svc

_FAMILY = 1
_BASE = datetime(2026, 1, 1, 9, 0, 0)


@pytest.fixture
def ledger(db):
    lg = Ledger(name='118001-测试账本', ledger_type='bank', family_id=_FAMILY)
    db.add(lg)
    db.flush()
    return lg


def _mk_pos(db, ledger_id, symbol='118001', shares=100, asset_type='fund'):
    p = Position(
        family_id=_FAMILY,
        ledger_id=ledger_id,
        symbol=symbol,
        name=symbol,
        market='CN_A',
        currency='CNY',
        quantity=Money.shares_to_min_unit(shares),
        avg_price=Money.yuan_to_price_units(1.0),
        current_price=Money.yuan_to_price_units(1.0),
        ownership_status='active',
        asset_type=asset_type,
    )
    db.add(p)
    db.flush()
    return p


def _mk_txn(db, ledger_id, *, position_id, shares, txn_type, **kw):
    t = Transaction(
        family_id=_FAMILY,
        position_id=position_id,
        ledger_id=ledger_id,
        symbol=kw.get('symbol', '118001'),
        position_name=kw.get('position_name'),
        asset_type=kw.get('asset_type'),
        txn_type=txn_type,
        quantity=Money.shares_to_min_unit(shares),
        price=Money.yuan_to_price_units(1.0),
        amount=10000,
        status='success',
        trade_date=_BASE,
        confirm_date=_BASE,
        created_at=_BASE,
        entry_status=kw.get('entry_status'),
        is_income=kw.get('is_income'),
        covered_position_id=kw.get('covered_position_id'),
    )
    db.add(t)
    db.flush()
    return t


def _mk_orphan(db, ledger_id, *, shares=30, txn_type='sell', **kw):
    kw.setdefault('entry_status', 'orphan')
    return _mk_txn(db, ledger_id, position_id=None, shares=shares, txn_type=txn_type, **kw)


def _with_buy_leg(db, ledger_id, pos, shares=100):
    """真实形态：持仓里的买入腿要把份额撑住，孤儿卖出才有可重算的正净额。"""
    return _mk_txn(db, ledger_id, position_id=pos.id, shares=shares, txn_type='buy', asset_type='fund')


def test_reattach_clears_orphan_and_recomputes(db, ledger):
    pos = _mk_pos(db, ledger.id)
    _with_buy_leg(db, ledger.id, pos)
    txn = _mk_orphan(db, ledger.id)

    result = svc.reattach_unowned(db, _FAMILY, [txn.id], pos.id, reason='工作台核对后挂回')

    db.flush()
    assert txn.position_id == pos.id
    assert txn.entry_status is None
    assert Money.min_unit_to_shares(pos.quantity) == 70
    assert result['recompute'] is True
    # payload 已经是「份」，不要再换算一次
    assert result['quantity_after'] == 70
    assert db.query(AdjustmentLog).filter_by(action='dangling_ref_reattach').count() == 1

    # 已经挂回的行不再是无归属，重复提交必须拒绝（防止一次点击写两遍）
    with pytest.raises(ValueError, match='不处于无归属状态'):
        svc.reattach_unowned(db, _FAMILY, [txn.id], pos.id)


def test_preview_is_read_only(db, ledger):
    pos = _mk_pos(db, ledger.id, shares=100)
    _with_buy_leg(db, ledger.id, pos)
    txn = _mk_orphan(db, ledger.id, shares=30)

    data = svc.preview_unowned_reattach(db, _FAMILY, [txn.id], pos.id)

    assert data['txn_count'] == 1
    assert data['quantity_before'] == 100
    assert data['quantity_if_recomputed'] == 70
    db.flush()
    assert txn.position_id is None
    assert txn.entry_status == 'orphan'
    assert Money.min_unit_to_shares(pos.quantity) == 100


def test_multiple_candidates_refuse_to_choose(db, ledger, monkeypatch):
    # 现行唯一约束让同账本同标的只能有一条持仓；用桩模拟历史脏数据里的多候选
    pos = _mk_pos(db, ledger.id)
    txn = _mk_orphan(db, ledger.id)
    fake = type('Pos', (), {'id': 999})()
    monkeypatch.setattr(svc, 'position_candidates', lambda *a, **k: ([fake, pos], None))

    with pytest.raises(ValueError, match='系统不会替你选'):
        svc.reattach_unowned(db, _FAMILY, [txn.id], pos.id)


def test_target_must_match_unique_candidate(db, ledger):
    pos = _mk_pos(db, ledger.id)
    other = _mk_pos(db, ledger.id, symbol='000001')
    txn = _mk_orphan(db, ledger.id)

    with pytest.raises(ValueError, match='唯一候选不一致'):
        svc.reattach_unowned(db, _FAMILY, [txn.id], other.id)
    assert pos.symbol == '118001' and other.symbol == '000001'


def test_gate_refuses_to_clear_position_with_flow_gap(db, ledger):
    # 持仓 100 份、买入 100 份，却有一笔 120 份卖出：派生为负，闸门必须整批拒绝
    pos = _mk_pos(db, ledger.id)
    _with_buy_leg(db, ledger.id, pos)
    txn = _mk_orphan(db, ledger.id, shares=120)
    txn_id, pos_id = txn.id, pos.id

    savepoint = db.begin_nested()  # 模拟视图的异常回滚，不连 fixture 的初始数据一起退掉
    try:
        with pytest.raises(ValueError, match='系统不会替你按流水清仓'):
            svc.reattach_unowned(db, _FAMILY, [txn_id], pos_id)
    finally:
        savepoint.rollback()
    assert db.query(Transaction).get(txn_id).position_id is None
    assert Money.min_unit_to_shares(db.query(Position).get(pos_id).quantity) == 100


def test_reattach_accepts_same_fund_code_across_legacy_prefix(db, ledger):
    """真库 2026-12-19：同一只场外基金的流水写法有 ``011341`` 与旧导入的 ``SZ011341``。

    两者归一身份都是 ``OTC:011341``；旧判据按标的名反查原始写法数成 2 个标的，
    单组也会被「混了多个标的」拒绝。归一身份后必须正常挂回。
    """
    name = '博时战略新材料主题混合C'
    pos = _mk_pos(db, ledger.id, symbol='011341', asset_type='fund')
    pos.name = name
    # 同标的另一条正常流水仍是旧写法 SZ011341（与真库 ledger 20 的存量一致）
    _mk_txn(
        db,
        ledger.id,
        position_id=pos.id,
        shares=100,
        txn_type='buy',
        symbol='SZ011341',
        position_name=name,
        asset_type='fund',
    )
    txn = _mk_orphan(db, ledger.id, symbol='011341', position_name=name, asset_type='fund', shares=30)

    result = svc.reattach_unowned(db, _FAMILY, [txn.id], pos.id)
    db.flush()

    assert txn.position_id == pos.id
    assert txn.entry_status is None
    assert result['recompute'] is True
    assert Money.min_unit_to_shares(pos.quantity) == 70
