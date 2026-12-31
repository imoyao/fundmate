# -*- coding: utf-8 -*-
"""转托管落库测试（2026-12-04）。

对应设计 docs/working-notes/venue-transfer-lof-arbitrage-design-2026-12-04.md §5 / §8。
数字取真实那笔：场外申购 390 份 @2.561（998.79 元），转托管后场内 390 份同价。

验收口径（每条都能"改回去必红"）：
- B1 两腿同 link_group_id、同额同量；
- B2 只落 sell + buy（**不是** withdraw + deposit——L1 净投入不会被顶高）；
- B3 费用只记转出腿，转入腿成本 = 原成本（realized = −fee）；
- B5 同幂等键重提 → 409，且不产生第二组；
- 身份换算：场外裸码 → 场内 `{MARKET}{CODE6}`，`fund` → `etf`；
- 碎股 390 份不被整手拦（etf 步长 100）。
"""

import json
from datetime import date

import pytest

from app.core.exceptions import SBException
from app.core.money import Money
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.position.venue_transfer_service import VenueTransferService

TRADE_DATE = date(2026, 2, 2)
KEY = 'b' * 32
SYMBOL_OTC = '161715'
SYMBOL_EX = 'SZ161715'
PRICE = 2.561
SHARES = 390


def _make_otc_position(make_position, make_transaction, *, quantity=SHARES, avg_price=PRICE):
    pos = make_position(
        symbol=SYMBOL_OTC,
        name='大宗商品LOF',
        asset_type='fund',
        market='CN_A',
        account_name='银河证券',
        quantity=quantity,
        avg_price=avg_price,
        current_price=avg_price,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=quantity,
        price=avg_price,
        confirm_date=date(2026, 1, 30),
        trade_date=date(2026, 1, 29),
        symbol=SYMBOL_OTC,
    )
    return pos


def _submit(db, pos, **kwargs):
    params = {
        'position_id': pos.id,
        'to_venue': 'EXCHANGE',
        'idempotency_key': KEY,
        'family_id': 1,
        'trade_date': TRADE_DATE,
    }
    params.update(kwargs)
    return VenueTransferService.submit_transfer(db, **params)


def _group(db, key=KEY):
    return db.query(Transaction).filter_by(link_group_id=key).order_by(Transaction.id).all()


def test_two_legs_paired_same_amount(db, make_position, make_transaction):
    """B1：两腿同组、同量同价、金额相等。"""
    pos = _make_otc_position(make_position, make_transaction)

    result = _submit(db, pos)

    assert result['direction'] == 'OTC->EXCHANGE'
    assert result['to_symbol'] == SYMBOL_EX
    legs = _group(db)
    assert [t.txn_type for t in legs] == ['sell', 'buy']
    sell, buy = legs
    assert sell.link_group_id == buy.link_group_id == KEY
    assert sell.quantity == buy.quantity == Money.shares_to_min_unit(SHARES)
    assert sell.price == buy.price == Money.yuan_to_price_units(PRICE)
    # 998.79 元 = 99879 分
    assert sell.amount == buy.amount == 99879


def test_only_sell_and_buy_never_deposit_withdraw(db, make_position, make_transaction):
    """B2：转托管不是存取——落成 withdraw + deposit 会把 L1 累计入金/出金各顶高一次。

    这条断言就是方案选择的核心证据：两腿必须是 L2（buy / sell），
    L1（deposit / withdraw）里一行都不能有。
    """
    pos = _make_otc_position(make_position, make_transaction)
    _submit(db, pos)
    types = {t.txn_type for t in db.query(Transaction).all()}
    assert 'withdraw' not in types
    assert 'deposit' not in types
    assert {'sell', 'buy'}.issubset(types)


def test_fee_only_on_out_leg_and_cost_carried(db, make_position, make_transaction):
    """B3：费用只记转出腿；转入腿成本 = 原成本，realized 恰为 −fee。"""
    pos = _make_otc_position(make_position, make_transaction)

    _submit(db, pos, fee=30.0)

    sell, buy = _group(db)
    assert sell.fee == Money.yuan_to_cents(30.0)
    assert buy.fee == 0
    assert sell.realized_pnl == -Money.yuan_to_cents(30.0)
    in_pos = db.query(Position).filter_by(symbol=SYMBOL_EX).first()
    assert in_pos.avg_price == Money.yuan_to_price_units(PRICE)  # 成本平移，未被费用抬高


def test_positions_move_and_identity_converted(db, make_position, make_transaction):
    """场外清仓（行保留 #2343）、场内新建：裸码→带前缀、fund→etf。"""
    pos = _make_otc_position(make_position, make_transaction)

    _submit(db, pos)

    out_pos = db.query(Position).filter_by(symbol=SYMBOL_OTC).first()
    assert out_pos.id == pos.id
    assert out_pos.quantity == 0
    assert out_pos.ownership_status == 'cleared'
    in_pos = db.query(Position).filter_by(symbol=SYMBOL_EX).first()
    assert in_pos is not None
    assert in_pos.asset_type == 'etf'  # 场内按 ETF 定价（position_price_job 分桶靠它）
    assert in_pos.quantity == Money.shares_to_min_unit(SHARES)
    assert in_pos.ledger_id == pos.ledger_id
    assert in_pos.name == '大宗商品LOF'
    assert in_pos.account_name == '银河证券'


def test_odd_lot_390_shares_not_blocked(db, make_position, make_transaction):
    """390 份不是 100 的整数倍：转入腿必须走 skip_lot_check（划转不是申报，D139）。"""
    pos = _make_otc_position(make_position, make_transaction)
    _submit(db, pos)
    in_pos = db.query(Position).filter_by(symbol=SYMBOL_EX).first()
    assert Money.min_unit_to_shares(in_pos.quantity) == SHARES


def test_duplicate_submit_conflicts_and_keeps_single_group(db, make_position, make_transaction):
    """B5：同幂等键重提 → 409；腿数仍是 2（不产生第二组）。"""
    pos = _make_otc_position(make_position, make_transaction)
    _submit(db, pos)

    with pytest.raises(SBException) as exc:
        _submit(db, pos)
    assert exc.value.status_code == 409
    assert len(_group(db)) == 2


def test_partial_transfer_keeps_remainder(db, make_position, make_transaction):
    """部分转托管：只转 100 份，场外留 290 份。"""
    pos = _make_otc_position(make_position, make_transaction)

    _submit(db, pos, quantity=100)

    out_pos = db.query(Position).filter_by(symbol=SYMBOL_OTC).first()
    assert Money.min_unit_to_shares(out_pos.quantity) == 290
    assert out_pos.ownership_status == 'active'
    in_pos = db.query(Position).filter_by(symbol=SYMBOL_EX).first()
    assert Money.min_unit_to_shares(in_pos.quantity) == 100


def test_same_venue_rejected(db, make_position, make_transaction):
    """转出转入同场所：报错，不落任何流水。"""
    pos = _make_otc_position(make_position, make_transaction)
    with pytest.raises(ValueError, match='相同'):
        _submit(db, pos, to_venue='OTC', idempotency_key='c' * 32)
    assert _group(db, 'c' * 32) == []


def test_cross_ledger_rejected(db, make_position, make_transaction):
    """跨账本迁移不在本版范围：显式拒绝，而不是静默按同账本处理。"""
    pos = _make_otc_position(make_position, make_transaction)
    with pytest.raises(ValueError, match='同一账户'):
        _submit(db, pos, ledger_id=(pos.ledger_id or 0) + 999, idempotency_key='d' * 32)


def test_transfer_extra_marks_leg_roles(db, make_position, make_transaction):
    """两腿的 extra.transfer 必须可被读侧识别（折叠与统计剔除都靠它）。"""
    pos = _make_otc_position(make_position, make_transaction)
    _submit(db, pos)
    sell, buy = _group(db)
    sell_meta = json.loads(sell.extra)['transfer']
    buy_meta = json.loads(buy.extra)['transfer']
    assert sell_meta['role'] == 'out' and buy_meta['role'] == 'in'
    assert sell_meta['direction'] == 'OTC->EXCHANGE'
    assert sell_meta['peer_symbol'] == SYMBOL_EX
    assert buy_meta['peer_symbol'] == SYMBOL_OTC
    assert sell_meta['group_no'] == buy_meta['group_no']
