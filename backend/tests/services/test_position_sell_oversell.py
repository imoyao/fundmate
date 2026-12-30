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
from app.services.position.position_sell_oversell import (
    FULL_EXIT_KEY,
    OVERSOLD_KEY,
    is_full_redemption,
    recompute_after_attach,
)
from app.services.position.position_service import PositionService
from app.tools.attach_orphan_sells import apply_plans, scan
from app.tools.snap_sell_dust import apply_plans as apply_dust_plans
from app.tools.snap_sell_dust import scan as scan_dust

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


def test_全仓赎回残留按账面份额落账并清仓(db, make_position):
    """尘埃方向：账单份额比账面少 0.4%，扣得动，但会留下一笔永远清不掉的残留。"""
    pos = _position(make_position, quantity=100, avg_price=1.2)

    outcome = _sell(db, pos.ledger_id, 99.6, price=1.3)

    assert outcome is None, '清仓仍返回 None（既有契约）'
    txn = _last_sell(db)
    assert txn.position_id == pos.id, '尘埃分支必须挂账，不能落孤儿'
    assert txn.quantity == Money.shares_to_min_unit(100), '份额对齐到账面，残留不留在持仓上'
    extra = json.loads(txn.extra or '{}')
    assert FULL_EXIT_KEY in extra, '对齐这件事必须留痕（与超卖用不同的键）'
    assert extra[FULL_EXIT_KEY]['statement_quantity'] == pytest.approx(99.6)
    assert extra[FULL_EXIT_KEY]['gap'] == pytest.approx(-0.4), 'gap 一律是「账单 − 账面」，负数即尘埃'
    # (1.3 − 1.2) × 100 份 = 10 元：按对齐后的份额结转
    assert txn.realized_pnl == Money.yuan_to_cents(10)

    db.refresh(pos)
    assert pos.quantity == 0
    assert pos.ownership_status == 'cleared'


def test_真实的部分卖出不会被当成全仓(db, make_position):
    """容差边界：卖 97% 属于真部分赎回（同批真库数据里最小差额 2.68%），必须保持 active。"""
    pos = _position(make_position, quantity=100)

    _sell(db, pos.ledger_id, 97)

    txn = _last_sell(db)
    assert FULL_EXIT_KEY not in json.loads(txn.extra or '{}')
    db.refresh(pos)
    assert pos.ownership_status == 'active'
    assert pos.quantity == Money.shares_to_min_unit(3)


@pytest.mark.parametrize(
    'sold, expected',
    [(99.6, True), (99.5, True), (99.4, False), (100, False), (100.5, False), (0, False)],
)
def test_全仓判定容差边界(sold, expected):
    """0.5% 是唯一容差口径：略少算全仓，正好卖光 / 超卖 / 差得远都不归它管。"""
    assert is_full_redemption(Money.shares_to_min_unit(sold), Money.shares_to_min_unit(100)) is expected


def test_尘埃修复工具把残留对齐到账面并清仓(db, make_position, make_transaction):
    """存量入口：扫描→补份额→重算，计数与审计都要对得上。"""
    pos = _position(make_position, quantity=0.4)
    make_transaction(
        pos.id,
        pos.ledger_id,
        txn_type='buy',
        quantity=100,
        price=1.2,
        symbol=SYMBOL,
        asset_type='fund',
        confirm_date=dt.date(2026, 12, 1),
    )
    sell = make_transaction(
        pos.id,
        pos.ledger_id,
        txn_type='sell',
        quantity=99.6,
        price=1.3,
        symbol=SYMBOL,
        asset_type='fund',
        confirm_date=dt.date(2026, 12, 9),
    )

    plans = scan_dust(db, 1, pos.ledger_id)
    assert [p['transaction_id'] for p in plans] == [sell.id]
    assert plans[0]['gap_quantity'] == pytest.approx(0.4)

    result = apply_dust_plans(db, 1, plans)
    db.commit()

    assert result == {'snapped': 1, 'positions': 1, 'cleared': 1, 'errors': []}
    db.refresh(sell)
    assert sell.quantity == Money.shares_to_min_unit(100), '卖出份额补到正好卖光'
    db.refresh(pos)
    assert pos.quantity == 0
    assert pos.ownership_status == 'cleared'


def test_尘埃修复工具不碰后面还有买入的持仓(db, make_position, make_transaction):
    """最后一笔不是卖出 ⇒ 残留可能是真的持仓，一个都不许动。"""
    pos = _position(make_position, quantity=1.4)
    for txn_type, qty, day in (
        ('buy', 100, dt.date(2026, 12, 1)),
        ('sell', 99.6, dt.date(2026, 12, 9)),
        ('buy', 1, dt.date(2026, 12, 12)),
    ):
        make_transaction(
            pos.id,
            pos.ledger_id,
            txn_type=txn_type,
            quantity=qty,
            price=1.2,
            symbol=SYMBOL,
            asset_type='fund',
            confirm_date=day,
        )

    assert scan_dust(db, 1, pos.ledger_id) == []
