# -*- coding: utf-8 -*-
"""可转债转股「账面价值结转」（#3607）的回归网（临时库，不连真库 invest.db）。

钉住五件事：
1. **真样本**（福蓉 SH113672 2026-01-26）通过：债腿金额 = 账面成本、股腿 = 成本 − 碎股现金、
   转换日已实现 = 0，且两腿差额（碎股现金）恰好等于转入的净现金；
2. **假阳性被拒**（晶能：卖债 ¥6,250 买正股 ¥6,350，债面值只有 ¥5,000）——面值守恒 27% 不过；
3. 下游卖出已实现按份额重述，合计减少量**严格等于** Δ成本（不是各笔各自四舍五入）；
4. 重复 apply 幂等拒绝、undo 完整回退（金额 / 成组标记 / 已实现）；
5. 容忍额取 `max(1 股价格, 面值 × 0.5%)`——碎股在数学上永远不足 1 股。
"""

from datetime import datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.reconciliation.models import AdjustmentLog
from app.domains.transactions.models import Transaction
from app.services.bond import bond_conversion_carryover as svc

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
    sells = [
        _txn(
            db,
            ledger_id,
            stock_pos.id,
            txn_type='sell',
            symbol='SH603327',
            price_yuan=11.40,
            amount_cents=673740,
            shares=591,
            day=datetime(2026, 6, 24, 9),
            realized=204190,
        ),
        _txn(
            db,
            ledger_id,
            stock_pos.id,
            txn_type='sell',
            symbol='SH603327',
            price_yuan=11.00,
            amount_cents=1100000,
            shares=1000,
            day=datetime(2026, 6, 24, 10),
            realized=305573,
        ),
    ]
    return bond, stock, sells


def test_furong_shape_carries_book_cost(db, ledger):
    bond, stock, sells = _furong(db, ledger.id)
    plan = svc.plan_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)

    assert plan['applicable'] is True, plan['block_reason']
    assert plan['face_match'] is True
    # 债账面成本 = **持仓均价 × 张数**（不是 withdraw 腿自己的市值价 136.554，那是导入写错的价）
    bond_pos = db.query(Position).filter_by(id=bond.position_id).one()
    assert plan['bond_book_cost_cents'] == Money.multiply_price_quantity(bond_pos.avg_price, bond.quantity)
    assert plan['bond_book_cost_cents'] == 1896404
    # 碎股现金取交割单口径：面值 − 股腿原金额
    assert plan['fractional_cash_cents'] == 153
    assert plan['stock_amount_after_cents'] == 1896404 - 153

    result = svc.apply_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)

    assert bond.amount == 1896404
    assert bond.realized_pnl == 0
    assert stock.amount == 1896251
    assert stock.price == 119186  # 金额是权威字段；价格 4 位取整差 2 分记进 extra
    assert result['group_no'].startswith('B20260126')
    assert bond.link_group_id == stock.link_group_id and bond.link_group_id
    assert '"role": "out"' in bond.extra and '"role": "in"' in stock.extra
    assert '"accounting": "book_value_carryover"' in stock.extra
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION).count() == 1


def test_downstream_realized_delta_equals_cost_delta(db, ledger):
    bond, stock, sells = _furong(db, ledger.id)
    before = sum(t.realized_pnl for t in sells)
    svc.apply_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)
    after = sum(t.realized_pnl for t in sells)

    delta = 1896251 - 1299847
    assert before - after == delta, '下游已实现减少量必须严格等于 Δ成本（零头不能丢在分行里）'
    # 符号翻转是这次修复的核心：账面「赚 5,097.63」→ 真实「亏 866.41」
    assert before == 509763
    assert after == -86641


def test_jingneng_arb_pair_is_rejected(db, ledger):
    """卖债 ¥6,250 + 买正股 ¥6,350，但债面值只有 ¥5,000 —— 这是双向套利，不是转股。"""
    bond_pos = _position(db, ledger.id, 'SH118034', name='晶能转债', asset_type='bond', avg_yuan=123.95)
    stock_pos = _position(db, ledger.id, 'SH688223', name='晶科能源', asset_type='stock', avg_yuan=6.35)
    bond = _txn(
        db,
        ledger.id,
        bond_pos.id,
        txn_type='withdraw',
        symbol='SH118034',
        price_yuan=125.0,
        amount_cents=625000,
        shares=50,
    )
    stock = _txn(
        db,
        ledger.id,
        stock_pos.id,
        txn_type='deposit',
        symbol='SH688223',
        price_yuan=6.35,
        amount_cents=635000,
        shares=1000,
    )
    plan = svc.plan_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)
    assert plan['applicable'] is False
    assert '面值守恒不过' in plan['block_reason']
    with pytest.raises(ValueError):
        svc.apply_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)


def test_second_apply_is_rejected(db, ledger):
    bond, stock, _ = _furong(db, ledger.id)
    svc.apply_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)
    plan = svc.plan_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)
    assert plan['applicable'] is False
    assert '成组标记' in plan['block_reason']


def test_undo_restores_everything(db, ledger):
    bond, stock, sells = _furong(db, ledger.id)
    before_sells = [t.realized_pnl for t in sells]
    result = svc.apply_carryover(db, _FAMILY, bond_txn_id=bond.id, stock_txn_id=stock.id)

    svc.undo_carryover(db, _FAMILY, result['log_id'])

    assert bond.amount == 1775202 and bond.price == 1365540
    assert stock.amount == 1299847 and stock.price == 81700
    assert bond.link_group_id is None and stock.link_group_id is None
    assert bond.extra is None and stock.extra is None
    assert [t.realized_pnl for t in sells] == before_sells
    assert db.query(AdjustmentLog).filter_by(action=svc.ACTION_UNDO).count() == 1


def test_tolerance_is_one_share_or_half_percent():
    # 面值 13,000 元：0.5% = 65 元 远大于 1 股（8.17 元）⇒ 取 65 元
    assert svc._tolerance_cents(1_300_000, 81_700) == 6_500
    # 小面值 1,000 元：1 股 100 元 大于 0.5%（5 元）⇒ 取 100 元，碎股永远不足 1 股
    assert svc._tolerance_cents(100_000, 1_000_000) == 10_000
