# -*- coding: utf-8 -*-
"""「卖出份额超过账面持仓」的落账口径（2026-12-14，账本 15 幽灵持仓的根因修复）。

## 锁的是什么

真库 2026-12-14：账本 15 一次历史导入留下 23 笔孤儿卖出，其中 20 笔卖出份额与持仓份额
只差舍入量级。旧行为把它们降级成 `position_id IS NULL` 的孤儿流水 —— 孤儿不参与任何
持仓派生，于是**份额一点不减**，页面一直显示「卖光了还在持有」。

本组用例钉死三件事：

1. 匹配到持仓时，卖出**一定**挂账（不再变孤儿），超出部分按事实清仓并留痕；
2. 没匹配到持仓时才落孤儿（既有降级行为不变，避免把「查不到」也硬挂）；
3. 异步侧（`recompute_after_attach`）只在**本次挂回的流水里有卖出**时放行清仓，
   其余情形维持 2026-11-16 的闸门语义（不拿流水猜清仓）。
"""

import datetime as dt
import json

import pytest

from app.core.money import Money
from app.domains.transactions.models import Transaction
from app.services.position_sell_oversell import OVERSOLD_KEY, recompute_after_attach
from app.services.position_service import PositionService
from app.tools.attach_orphan_sells import apply_plans, scan

SYMBOL = '070009'


def _position(make_position, **kwargs):
    payload = {
        'symbol': SYMBOL,
        'name': '嘉实超短债C',
        'account_name': '腾讯理财通',
        'quantity': 100,
        'avg_price': 1.2,
        'asset_type': 'fund',
    }
    payload.update(kwargs)
    return make_position(**payload)


def _sell(db, ledger_id, quantity, price=1.3, symbol=SYMBOL, **kwargs):
    data = {
        'symbol': symbol,
        'name': '嘉实超短债C',
        'ledger_id': ledger_id,
        'quantity': quantity,
        'avg_price': price,
        'trade_date': dt.datetime(2026, 12, 8),
        'confirm_date': dt.date(2026, 12, 9),
        'family_id': 1,
    }
    data.update(kwargs)
    return PositionService.process_orphan_sell_or_withdraw(db, data)


def _last_sell(db) -> Transaction:
    return db.query(Transaction).filter(Transaction.txn_type == 'sell').order_by(Transaction.id.desc()).first()


def test_卖出份额超过持仓时挂账并清仓而不是落孤儿(db, make_position):
    """核心回归：全仓赎回的份额比账面多一点（舍入）时，必须挂账清仓。"""
    pos = _position(make_position)

    outcome = _sell(db, pos.ledger_id, 100.5)

    assert outcome is None, '清仓仍返回 None（既有契约），但流水必须挂在持仓上'
    txn = _last_sell(db)
    assert txn.position_id == pos.id, f'卖出必须挂到持仓 {pos.id}，实际 {txn.position_id}（孤儿 ⇒ 份额永不扣减）'
    assert txn.entry_status is None, '挂上了就不该再留 orphan 标记（否则工作台每轮重新捞出来）'
    assert txn.quantity == Money.shares_to_min_unit(100.5), '流水份额按账单事实落，不按账面钳'

    db.refresh(pos)
    assert pos.quantity == 0, '卖光了持仓就该是 0'
    assert pos.ownership_status == 'cleared', '清仓要打 cleared（#2343：行保留，不删行）'
    assert pos.cleared_at is not None, '清仓日取这笔卖出的确认日'


def test_超卖部分写进extra留痕且已实现盈亏只按能扣的份额算(db, make_position):
    """超出账面的那部分没有成本基准，不能拿它虚增已实现收益。"""
    pos = _position(make_position, quantity=100, avg_price=1.2)

    _sell(db, pos.ledger_id, 100.5, price=1.3)

    txn = _last_sell(db)
    extra = json.loads(txn.extra or '{}')
    assert OVERSOLD_KEY in extra, '超出账面的事实必须留痕（审计 / 排障入口）'
    assert extra[OVERSOLD_KEY]['statement_quantity'] == pytest.approx(100.5)
    assert extra[OVERSOLD_KEY]['book_quantity'] == pytest.approx(100)
    assert extra[OVERSOLD_KEY]['gap'] == pytest.approx(0.5)
    # (1.3 − 1.2) × 100 份 = 10 元；若按 100.5 份算会多出 0.05 元永远对不平
    assert txn.realized_pnl == Money.yuan_to_cents(10)


def test_没有匹配到持仓时仍落孤儿(db, make_position):
    """降级行为不变：确实查不到持仓才落孤儿（此时没有持仓可扣，不算幽灵）。"""
    pos = _position(make_position)

    _sell(db, pos.ledger_id, 10, symbol='999999', name='查无此基金')

    txn = _last_sell(db)
    assert txn.position_id is None
    assert txn.entry_status == 'orphan'


def test_部分卖出不受超卖分支影响(db, make_position):
    """份额够扣时走原路径：扣减、保持 active、不写 oversold 留痕。"""
    pos = _position(make_position, quantity=100)

    _sell(db, pos.ledger_id, 40)

    txn = _last_sell(db)
    assert txn.position_id == pos.id
    assert OVERSOLD_KEY not in json.loads(txn.extra or '{}')
    db.refresh(pos)
    assert pos.quantity == Money.shares_to_min_unit(60)
    assert pos.ownership_status == 'active'


def test_挂回卖出流水后按事实清仓(db, make_position, make_transaction):
    """异步侧：夜间回填/修复工具把一笔孤儿卖出挂上来后，份额要跟上（否则只补了指针）。"""
    pos = _position(make_position, quantity=100)
    make_transaction(pos.id, pos.ledger_id, txn_type='buy', quantity=100, price=1.2, symbol=SYMBOL, asset_type='fund')
    orphan_sell = make_transaction(
        None,
        pos.ledger_id,
        txn_type='sell',
        quantity=100.5,
        price=1.3,
        symbol=SYMBOL,
        asset_type='fund',
        entry_status='orphan',
    )

    orphan_sell.position_id = pos.id
    db.flush()
    assert recompute_after_attach(db, pos.id, [orphan_sell.id]) is True

    db.refresh(pos)
    assert pos.ownership_status == 'cleared'
    assert pos.quantity == 0


def test_挂回的流水里没有卖出时仍被闸门拦住(db, make_position, make_transaction):
    """2026-11-16 的闸门不能被顺手拆掉：挂回来的是买入、净额却 ≤ 0 时，不许清仓。"""
    pos = _position(make_position, quantity=100)
    make_transaction(pos.id, pos.ledger_id, txn_type='sell', quantity=150, price=1.2, symbol=SYMBOL, asset_type='fund')
    orphan_buy = make_transaction(
        None, pos.ledger_id, txn_type='buy', quantity=10, price=1.2, symbol=SYMBOL, asset_type='fund'
    )

    orphan_buy.position_id = pos.id
    db.flush()
    with pytest.raises(ValueError):
        recompute_after_attach(db, pos.id, [orphan_buy.id])

    db.refresh(pos)
    assert pos.quantity == Money.shares_to_min_unit(100), '闸门拒绝时份额一字不动'
    assert pos.ownership_status == 'active'


def test_修复工具只挂唯一候选持仓并清仓(db, make_position, make_transaction):
    """存量修复入口：扫描→挂回→重算，清仓计数与审计都要对得上。"""
    pos = _position(make_position, quantity=100)
    make_transaction(pos.id, pos.ledger_id, txn_type='buy', quantity=100, price=1.2, symbol=SYMBOL, asset_type='fund')
    orphan_sell = make_transaction(
        None,
        pos.ledger_id,
        txn_type='sell',
        quantity=100.5,
        price=1.3,
        symbol=SYMBOL,
        asset_type='fund',
        entry_status='orphan',
    )

    plans = scan(db, 1, pos.ledger_id)
    attachable = [p for p in plans if p['verdict'] == 'attach']
    assert [p['transaction_id'] for p in attachable] == [orphan_sell.id]
    assert attachable[0]['position_id'] == pos.id

    result = apply_plans(db, 1, plans)
    db.commit()

    assert result == {'attached': 1, 'positions': 1, 'cleared': 1, 'errors': []}
    db.refresh(orphan_sell)
    assert orphan_sell.position_id == pos.id
    assert orphan_sell.entry_status is None
    db.refresh(pos)
    assert pos.ownership_status == 'cleared'


def test_修复工具对没有持仓的孤儿不动手(db, make_position, make_transaction):
    """没有唯一候选持仓时只报告不写库 —— 挂错持仓比不挂更糟。"""
    pos = _position(make_position)
    orphan = make_transaction(
        None,
        pos.ledger_id,
        txn_type='sell',
        quantity=10,
        price=1.3,
        symbol='999999',
        asset_type='fund',
        entry_status='orphan',
    )

    plans = scan(db, 1, pos.ledger_id)
    assert [p['verdict'] for p in plans if p['transaction_id'] == orphan.id] == ['no_active_position']
    assert apply_plans(db, 1, plans) == {'attached': 0, 'positions': 0, 'cleared': 0, 'errors': []}
    db.refresh(orphan)
    assert orphan.position_id is None
