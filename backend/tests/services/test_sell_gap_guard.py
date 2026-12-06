# -*- coding: utf-8 -*-
"""卖出前兜底（D152 第 4 点）判据：四道门 + 缺口收窄。

真库基线（2026-12-06）：161715 那笔 1-28 场外申购 390 份 → 2-25 场内卖 390 份，
中间转托管从未记录 ⇒ 本判据必须给出 ``gap=390 / otc_position_id / reason=no_exchange_buy``。
"""

from datetime import date, datetime

import pytest

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.services.sell_gap_guard import REASON_NO_BUY, REASON_PARTIAL, evaluate_sell_gaps

TODAY = date(2026, 12, 6)


def _ledger(db, name: str, ledger_type: str = 'stock') -> int:
    ledger = Ledger(name=name, ledger_type=ledger_type, family_id=1)
    db.add(ledger)
    db.commit()
    return ledger.id


def _sell(ledger_id: int, **kwargs) -> dict:
    row = {
        'symbol': 'SZ161715',
        'name': '大宗商品LOF',
        'type': 'etf',
        'op_type': 'sell',
        'quantity': 390.0,
        'trade_date': '2026-02-25',
        'ledger_id': ledger_id,
    }
    row.update(kwargs)
    return row


def _otc(
    db,
    make_position,
    make_transaction,
    ledger_id: int,
    *,
    symbol: str = '161715',
    quantity: float = 390.0,
    buy_on: date = date(2026, 1, 28),
):
    """场外持仓 + 一笔场外买入流水（时序门的证据）。"""
    position = make_position(
        symbol=symbol,
        name='大宗商品LOF' if symbol == '161715' else '测试基金',
        asset_type='fund',
        ledger_id=ledger_id,
        quantity=quantity,
        avg_price=2.5607,
        current_price=2.56,
    )
    if buy_on:
        make_transaction(
            position_id=position.id,
            ledger_id=ledger_id,
            txn_type='buy',
            quantity=quantity,
            price=2.5607,
            amount=quantity * 2.5607,
            trade_date=datetime(buy_on.year, buy_on.month, buy_on.day),
            confirm_date=buy_on,
            symbol=symbol,
        )
    return position


def _proposals(db, rows):
    return evaluate_sell_gaps(db, 1, rows, today=TODAY)['proposals']


def test_proposes_transfer_when_otc_balance_covers_gap(db, make_position, make_transaction):
    """四门全过 ⇒ 给出可确认的转托管来源（161715 真库形态）。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, ledger_id)

    items = _proposals(db, [_sell(ledger_id)])

    assert len(items) == 1
    item = items[0]
    assert item['symbol'] == '161715'
    assert item['exchange_symbol'] == 'SZ161715'
    assert item['gap'] == pytest.approx(390.0)
    assert item['otc_quantity'] == pytest.approx(390.0)
    assert item['transfer_quantity'] == pytest.approx(390.0)
    assert item['short_by'] == pytest.approx(0.0)
    assert item['reason'] == REASON_NO_BUY
    # 到账日缺省 = 卖出日前一个交易日（2-25 周三 → 2-24 周二）
    assert item['suggested_transfer_date'] == '2026-02-24'


def test_no_proposal_for_pure_otc_fund(db, make_position, make_transaction):
    """门 1：场内根本没有这个标的（00 段场外基金）⇒ 不提示。

    行必须写成**场内形态**（`SZ` 前缀 + type=etf）才走得到这道门：只写裸码 + type=fund
    会在 `_parse_rows` 就被当成场外赎回筛掉，那样断言抓不到门 1 的变异（实测踩过）。
    """
    ledger_id = _ledger(db, '天天基金')
    _otc(db, make_position, make_transaction, ledger_id, symbol='004369', quantity=1000.0)

    rows = [_sell(ledger_id, symbol='SZ004369', name='前海开源聚财宝B', type='etf', quantity=1000.0)]
    assert _proposals(db, rows) == []


def test_no_proposal_when_exchange_position_explains_the_sell(db, make_position, make_transaction):
    """缺口 ≤ 0：场内本来就持有 390 份 ⇒ 正常卖出，不能提示（否则误伤每笔卖出）。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, ledger_id)
    make_position(
        symbol='SZ161715',
        name='大宗商品LOF',
        asset_type='etf',
        ledger_id=ledger_id,
        quantity=390.0,
        avg_price=2.5607,
        current_price=2.6,
    )

    assert _proposals(db, [_sell(ledger_id)]) == []


def test_partial_gap_keeps_partial_reason(db, make_position, make_transaction):
    """场内买过 300、卖 390 ⇒ 缺口 90，文案要走「漏记买入 / 场外转入」二选一。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, ledger_id)
    make_position(
        symbol='SZ161715',
        name='大宗商品LOF',
        asset_type='etf',
        ledger_id=ledger_id,
        quantity=300.0,
        avg_price=2.5,
        current_price=2.6,
    )

    items = _proposals(db, [_sell(ledger_id)])

    assert len(items) == 1
    assert items[0]['gap'] == pytest.approx(90.0)
    assert items[0]['reason'] == REASON_PARTIAL


def test_no_proposal_across_ledgers(db, make_position, make_transaction):
    """门 2：转托管本版不支持跨账本——场外份额在另一本账时不算「可转来源」。"""
    otc_ledger = _ledger(db, '天天基金')
    stock_ledger = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, otc_ledger)

    assert _proposals(db, [_sell(stock_ledger)]) == []


def test_no_proposal_before_transfer_window(db, make_position, make_transaction):
    """门 4：场外买入在卖出前一天，T+2 还没到场内 ⇒ 不可能已经转过来。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, ledger_id, buy_on=date(2026, 2, 24))

    assert _proposals(db, [_sell(ledger_id)]) == []


def test_prior_batch_buy_covers_gap(db, make_position, make_transaction):
    """同一批里先买 390 再卖 390：份额在批内就有来源，不该问转托管。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, ledger_id)

    rows = [_sell(ledger_id, op_type='buy', quantity=390.0), _sell(ledger_id)]

    assert _proposals(db, rows) == []


def test_otc_redeem_row_is_ignored(db, make_position, make_transaction):
    """场外口径的赎回（裸码 + type=fund）不是场内卖出，转托管不适用。"""
    ledger_id = _ledger(db, '天天基金')
    _otc(db, make_position, make_transaction, ledger_id)

    rows = [_sell(ledger_id, symbol='161715', type='fund')]
    assert _proposals(db, rows) == []


def test_short_by_when_otc_balance_less_than_gap(db, make_position, make_transaction):
    """场外只有 300、卖掉 390 ⇒ 转 300，余 90 仍会落孤儿，必须让用户看见。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    _otc(db, make_position, make_transaction, ledger_id, quantity=300.0)

    items = _proposals(db, [_sell(ledger_id)])

    assert len(items) == 1
    assert items[0]['transfer_quantity'] == pytest.approx(300.0)
    assert items[0]['short_by'] == pytest.approx(90.0)


def test_quantity_input_is_shares_not_min_units(db, make_position, make_transaction):
    """行的 quantity 是「份」（前端原样回传），持仓是 4 位最小单位——两者不能混算。"""
    ledger_id = _ledger(db, '同花顺（银河证券）')
    position = _otc(db, make_position, make_transaction, ledger_id, quantity=0.5)

    assert position.quantity == Money.shares_to_min_unit(0.5)
    items = _proposals(db, [_sell(ledger_id, quantity=0.5)])
    assert len(items) == 1
    assert items[0]['otc_quantity'] == pytest.approx(0.5)


def test_confirmed_transfer_makes_the_sell_attachable(db, make_position, make_transaction):
    """端到端：确认后补两腿 ⇒ 场内持仓出现、缺口归零，卖出不再落孤儿。

    这是第 4 点存在的**唯一理由**：不是让提示更好看，而是把「孤儿」这个结果
    从机制上消掉——卖出提交时场内已有份额可扣。
    """
    from app.services.venue_transfer_service import VenueTransferService

    ledger_id = _ledger(db, '同花顺（银河证券）')
    otc = _otc(db, make_position, make_transaction, ledger_id)

    proposals = _proposals(db, [_sell(ledger_id)])
    assert len(proposals) == 1
    item = proposals[0]

    VenueTransferService.submit_transfer(
        db,
        position_id=item['otc_position_id'],
        to_venue='EXCHANGE',
        idempotency_key='a' * 32,
        family_id=1,
        quantity=item['transfer_quantity'],
        trade_date=date(2026, 2, 24),
    )

    exchange_position = (
        db.query(Position)
        .filter(Position.ledger_id == ledger_id, Position.symbol == item['exchange_symbol'])
        .first()
    )
    assert exchange_position is not None
    assert Money.min_unit_to_shares(exchange_position.quantity) == pytest.approx(item['gap'])
    # 转完之后缺口为 0 ⇒ 不再提示，卖出直接挂得上这个持仓
    assert _proposals(db, [_sell(ledger_id)]) == []
    assert otc.id != exchange_position.id
