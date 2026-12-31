# -*- coding: utf-8 -*-
"""LOF 套利待办派生（2026-12-06）。

设计：``docs/working-notes/lof-arbitrage-entry-flow-2026-12-06.md``。
每条断言都对应真库实测过的坑（尤其「同码股票不算场内痕迹」与「净额逐笔扣减」）：

| 编号 | 断言 | 变异探针（删掉实现后必须红） |
|---|---|---|
| L1 | 纯场外基金不出现在待办 | 去掉「场内可交易」门 → 必红 |
| L2 | 深市 16x 段新买入 → ``new_buy`` + 预计可转日 | 去掉静态段判据 → 必红 |
| L3 | 同码股票的场内流水**不算**该基金的场内痕迹 | 去掉 ``asset_type == 'etf'`` → 必红（实测 002165/000620 被误列） |
| L4 | 老仓、无场内痕迹 → 不提示（避免长期场外持有被当待办） | 去掉 ``FRESH_BUY_DAYS`` 判据 → 必红 |
| L5 | 老仓 + 有场内痕迹 → ``exchange_trace``，且**不编**预计日期 | 去掉「老仓不编日期」→ 断言 None 必红 |
| L6 | 部分转托管后待办份额 = 净额（390 − 100） | 用「有这只基金就提示一次」的布尔判据 → 必红 |
| L7 | 全额转出后待办消失、场内行进 ``ready_to_sell`` | 只改一侧 → 必红 |
"""

from datetime import date, datetime

import pytest

from app.domains.securities.models import Security
from app.services.position.lof_transfer_todo import build_lof_transfer_todos
from app.services.position.venue_transfer_service import VenueTransferService

TODAY = date(2026, 12, 6)
SYMBOL_OTC = '161715'
SYMBOL_EX = 'SZ161715'
PRICE = 2.561
SHARES = 390


def _otc(make_position, make_transaction, *, symbol=SYMBOL_OTC, quantity=SHARES, buy_on=date(2026, 12, 1)):
    """场外持仓 + 一条买入流水（买入日是「新鲜度」判据的唯一来源）。"""
    pos = make_position(
        symbol=symbol,
        name='大宗商品LOF',
        asset_type='fund',
        market='CN_A',
        account_name='银河证券',
        quantity=quantity,
        avg_price=PRICE,
        current_price=PRICE,
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=quantity,
        price=PRICE,
        symbol=symbol,
        trade_date=datetime(buy_on.year, buy_on.month, buy_on.day),
    )
    return pos


def _todos(db, **kwargs):
    kwargs.setdefault('today', TODAY)
    return build_lof_transfer_todos(db, 1, **kwargs)


def test_pure_otc_fund_not_listed_is_ignored(db, make_position, make_transaction):
    """L1：代码段既非场内、也无场内痕迹 ⇒ 不出现在待办（否则 220 条全变待办）。"""
    _otc(make_position, make_transaction, symbol='004369', quantity=16.04)

    assert _todos(db)['pending_transfer'] == []


def test_fresh_shenzhen_fund_buy_becomes_pending(db, make_position, make_transaction):
    """L2：深市 16x 段刚买入 ⇒ new_buy；到账日**已过**时只说「已可转」，不给过期日期。"""
    pos = _otc(make_position, make_transaction, buy_on=date(2026, 12, 1))

    items = _todos(db)['pending_transfer']

    assert len(items) == 1
    item = items[0]
    assert item['position_id'] == pos.id
    assert item['reason'] == 'new_buy'
    assert item['quantity'] == pytest.approx(SHARES)
    assert item['last_buy_date'] == '2026-12-01'
    # 2026-12-01(二) + 2 个交易日 = 12-03(四)，今天 12-06 已过 ⇒ 不给过期日期、标已可转
    assert item['estimated_ready_date'] is None
    assert item['transferable_now'] is True


def test_fresh_buy_within_window_gets_estimated_date(db, make_position, make_transaction):
    """L2b：刚买、到账日未到 ⇒ 下发预计可转日（前端据此显示「预计 X 可转」）。"""
    _otc(make_position, make_transaction, buy_on=date(2026, 12, 4))

    item = _todos(db)['pending_transfer'][0]

    # 2026-12-04(五) + 2 个交易日 = 12-08(二)
    assert item['estimated_ready_date'] == '2026-12-08'
    assert item['transferable_now'] is False


def test_same_code_stock_flow_is_not_exchange_trace(db, make_position, make_transaction):
    """L3：`SZ002165` 是股票，不能证明场外 002165 这只基金「用过场内」。

    真库实测（2026-12-06）：只按 symbol 前缀匹配时，002165 汇添富达欣 / 000620
    易方达现金增利 被误列成待转托管——两笔同码股票流水喂进去的。
    """
    _otc(make_position, make_transaction, symbol='002165', quantity=0.56, buy_on=date(2026, 6, 1))
    make_transaction(
        position_id=None,
        ledger_id=1,
        txn_type='buy',
        quantity=100,
        price=10.0,
        symbol='SZ002165',
        asset_type='stock',
        trade_date=datetime(2026, 6, 1),
    )

    assert _todos(db)['pending_transfer'] == []


def test_stale_holding_without_trace_is_ignored(db, make_position, make_transaction):
    """L4：老仓、场内无任何痕迹 ⇒ 视为场外长期持有，不提示。"""
    _otc(make_position, make_transaction, buy_on=date(2026, 6, 1))

    assert _todos(db)['pending_transfer'] == []


def test_stale_holding_with_trace_is_pending_without_fake_date(db, make_position, make_transaction):
    """L5：老仓但场内确有该基金记录 ⇒ 提示，且**不编**预计日期。"""
    pos = _otc(make_position, make_transaction, buy_on=date(2026, 6, 1))
    db.add(Security(symbol=SYMBOL_EX, name='大宗商品LOF', market='CN_A', type='etf', currency='CNY'))
    db.flush()

    items = _todos(db)['pending_transfer']

    assert [it['position_id'] for it in items] == [pos.id]
    assert items[0]['reason'] == 'exchange_trace'
    assert items[0]['estimated_ready_date'] is None


def test_partial_transfer_leaves_net_quantity(db, make_position, make_transaction):
    """L6：转 100 份后待办剩 290 份（净额逐笔扣减，不是「有这只基金就提示一次」）。"""
    pos = _otc(make_position, make_transaction)
    VenueTransferService.submit_transfer(
        db,
        position_id=pos.id,
        to_venue='EXCHANGE',
        idempotency_key='c' * 32,
        family_id=1,
        quantity=100,
        trade_date=date(2026, 12, 2),
    )

    items = _todos(db)['pending_transfer']

    assert len(items) == 1
    assert items[0]['quantity'] == pytest.approx(290)


def test_full_transfer_moves_item_to_ready_to_sell(db, make_position, make_transaction):
    """L7：全额转出 ⇒ 待转托管消失、场内行出现在待卖出。"""
    pos = _otc(make_position, make_transaction)
    VenueTransferService.submit_transfer(
        db,
        position_id=pos.id,
        to_venue='EXCHANGE',
        idempotency_key='d' * 32,
        family_id=1,
        trade_date=date(2026, 12, 2),
    )

    todos = _todos(db)

    assert todos['pending_transfer'] == []
    assert len(todos['ready_to_sell']) == 1
    ready = todos['ready_to_sell'][0]
    assert ready['symbol'] == SYMBOL_EX
    assert ready['quantity'] == pytest.approx(SHARES)
    assert ready['transferred_on'] == '2026-12-02'
    assert ready['group_no']
