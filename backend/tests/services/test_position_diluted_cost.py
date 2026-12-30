# -*- coding: utf-8 -*-
"""券商口径摊薄成本（D81 副列）的计算与注入。

钉住三件事：
1. 公式 = 净投入（含费）÷ 剩余份额，与券商 App 的口径一致；
2. 有锚点时锚点前流水不计（否则锚点前买入被重复计一遍，成本虚高）；
3. 净投入 ≤ 0 时返回 None 而不是 0 或负数（本金已收回，「还差多少回本」不成立）。
"""

from datetime import date, datetime

import pytest

from app.core.money import Money
from app.services.position.position_diluted_cost import attach_diluted_cost, build_diluted_costs


@pytest.fixture()
def ledger(db):
    from app.domains.ledgers.models import Ledger

    row = Ledger(family_id=1, name='测试账户', ledger_type='stock')
    db.add(row)
    db.flush()
    return row


def test_摊薄成本等于净投入含费除以剩余份额(db, ledger, make_position, make_transaction):
    """买 100@10(费5) + 买 100@12(费5) − 卖 50@15(费5)，剩 150 份。

    净投入 = (1000+5) + (1200+5) − (750−5) = 1465 元 ⇒ 1465/150 = 9.7667 元/份。
    """
    pos = make_position(symbol='SH600000', quantity=150, avg_price=11, ledger_id=ledger.id)
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=10, fee=500, confirm_date=date(2026, 1, 5))
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=12, fee=500, confirm_date=date(2026, 1, 6))
    make_transaction(pos.id, ledger.id, txn_type='sell', quantity=50, price=15, fee=500, confirm_date=date(2026, 1, 7))

    costs = build_diluted_costs(db, [pos])
    assert Money.price_units_to_yuan(costs[pos.id]) == pytest.approx(9.7667, abs=1e-4)


def test_有锚点时锚点前流水不计(db, ledger, make_position, make_transaction):
    """快照 100 份 @8 元；锚点后的买入 50@10 才算。

    净投入 = 800 + 500 = 1300 元 / 150 份 = 8.6667。锚点前的 100@5 若被计入会变成
    (500+800+500)/150 = 12 元——那正是「重复计一遍」的典型错值。
    """
    pos = make_position(
        symbol='SH600001',
        quantity=150,
        avg_price=8,
        ledger_id=ledger.id,
        # snapshot_quantity 是 min_unit、snapshot_avg_price 是 price_units，
        # make_position 只替 quantity / avg_price / current_price 换算，这两列必须自己转
        snapshot_quantity=Money.shares_to_min_unit(100),
        snapshot_avg_price=Money.yuan_to_price_units(8),
        snapshot_date=date(2026, 1, 1),
        anchor_kind='manual',
    )
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=5, fee=0, confirm_date=date(2025, 12, 1))
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=50, price=10, fee=0, confirm_date=date(2026, 2, 1))

    costs = build_diluted_costs(db, [pos])
    assert Money.price_units_to_yuan(costs[pos.id]) == pytest.approx(8.6667, abs=1e-4)


def test_本金已收回时不返回摊薄成本(db, ledger, make_position, make_transaction):
    """买 100@10（1000 元）后卖 200@20（4000 元）⇒ 净投入 −3000，摊薄成本无意义。

    返回 0 会让前端显示「成本 0 元、浮盈无限大」，返回负数更糟——所以这条持仓直接不出现在
    结果里，由调用方渲染成 `--`。
    """
    pos = make_position(symbol='SH600002', quantity=0, avg_price=10, ledger_id=ledger.id)
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=10, fee=0, trade_date=datetime(2026, 1, 5))
    make_transaction(pos.id, ledger.id, txn_type='sell', quantity=200, price=20, fee=0, trade_date=datetime(2026, 1, 6))

    assert pos.id not in build_diluted_costs(db, [pos])


def test_注入到列表行时无值为None(db, ledger, make_position, make_transaction):
    """`attach_diluted_cost` 原地补 `diluted_cost`（元）；算不出的给 None，不是 0。"""
    pos = make_position(symbol='SH600003', quantity=100, avg_price=10, ledger_id=ledger.id)
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=10, fee=0, confirm_date=date(2026, 1, 5))
    items = [{'id': pos.id, 'symbol': 'SH600003'}, {'id': 99999, 'symbol': 'NOPE'}]

    result = attach_diluted_cost(db, items, [pos])

    assert result is items
    assert result[0]['diluted_cost'] == pytest.approx(10.0)
    assert result[1]['diluted_cost'] is None


def test_持仓分页接口带上摊薄成本(db, ledger, make_position, make_transaction):
    """端到端：`GET /api/ledgers/<id>/positions/` 的 items 里必须有 `diluted_cost`。

    前三个用例测的是纯函数，即使接线漏了也全绿——用户看到的页面仍然没有副列。
    这条走真正的分页入口，钉住「字段确实出现在响应结构里」。
    """
    from app.services.ledger.ledger_service import LedgerService

    pos = make_position(symbol='SH600004', quantity=150, avg_price=11, ledger_id=ledger.id)
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=10, fee=500, confirm_date=date(2026, 1, 5))
    make_transaction(pos.id, ledger.id, txn_type='buy', quantity=100, price=12, fee=500, confirm_date=date(2026, 1, 6))
    make_transaction(pos.id, ledger.id, txn_type='sell', quantity=50, price=15, fee=500, confirm_date=date(2026, 1, 7))

    items, total = LedgerService.get_positions_paginated(db, ledger.id, 1, 20)

    assert total == 1
    assert 'diluted_cost' in items[0], '持仓分页必须下发摊薄成本，否则前端副列永远空着'
    assert items[0]['diluted_cost'] == pytest.approx(9.7667, abs=1e-4)
    # 主列口径不变：持仓成本仍是移动加权值（与摊薄成本是两个数）
    assert items[0]['avg_price'] == pytest.approx(11.0, abs=1e-4)
