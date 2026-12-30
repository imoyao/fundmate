# -*- coding: utf-8 -*-
"""叠加层复权换算（#3625）：单位净值口径的成本 / 成交价 → 累计净值口径。

## 为什么需要这组断言

真机 160222：主曲线画累计净值（2.4144~2.5162），成本线画单位成本（0.8171~1.3405），
两者差 3.4 倍。同一根轴上叠起来，ECharts 按全系列取值域 ⇒ 净值曲线只剩 5.5% 高度
（用户报的「勾选买卖点后走势变平」）。修法是**换算**而不是换口径：主曲线继续画
累计净值（单位净值在除息日跳空会画成假暴跌，#2171 已定），把叠加层搬到同一空间。

## 三条必须钉住的规则

1. 等价成本 = 单位成本 + **买入时刻**的累积分红（``c(d_buy)``）；
2. **不能用当日 c**：那会让成本线随分红积累不断上漂——看着也在涨，却哪天的成本
   都不代表（这是本卡最容易写错的一步，`test_sell_keeps_buy_day_offset` 专钉它）；
3. **无分红标的是恒等映射**：``avg_cost_acc_yuan == avg_cost_yuan`` 逐点相等，
   保证既有标的的观感与 #3625 之前逐字节一致。
"""

from datetime import date, datetime

from app.services.timeline.trade_timeline import build_trade_timeline
from app.services.timeline.trade_timeline_values import CumDividendSeries


def _day(y, m, d):
    return datetime(y, m, d, 10, 0, 0)


def _seed_position(make_position, symbol='004369', quantity=100.0, avg_price=1.0, account='测试账户'):
    return make_position(symbol=symbol, quantity=quantity, avg_price=avg_price, account_name=account)


def _txn(make_transaction, pos, **kwargs):
    kwargs.setdefault('symbol', pos.symbol)
    kwargs.setdefault('position_id', pos.id)
    kwargs.setdefault('ledger_id', pos.ledger_id)
    return make_transaction(**kwargs)


def _series(pairs):
    """[(date, 累积分红/份)] → CumDividendSeries（按日升序，调用方保证）。"""
    return CumDividendSeries(days=[d for d, _ in pairs], values=[v for _, v in pairs])


def test_cost_line_and_points_use_buy_day_cum_dividend(db, make_position, make_transaction):
    """买入日 c=1.5：成本 1.0 元/份 → 累计口径 2.5；成交价同样换算。"""
    pos = _seed_position(make_position)
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.0,
        amount=100,
        trade_date=_day(2026, 1, 5),
    )

    result = build_trade_timeline(
        db,
        symbol='004369',
        family_id=1,
        cum_dividends=_series([(date(2026, 1, 1), 1.5)]),
    )

    line = result['cost_line'][-1]
    assert line['avg_cost_yuan'] == 1.0, '真实买入均价不变（tooltip 双显用）'
    assert line['avg_cost_acc_yuan'] == 2.5, '累计口径 = 1.0 + 1.5'

    point = result['points'][0]
    assert point['price_yuan'] == 1.0
    assert point['price_acc_yuan'] == 2.5
    # 首笔之前没有持仓 → 没有参照，不能造出「成本 0」
    assert point['cost_before_avg_yuan'] is None
    assert point['cost_before_acc_yuan'] is None


def test_sell_keeps_buy_day_offset(db, make_position, make_transaction):
    """**卖出日 c 已涨到 2.0，成本线仍只用买入日的 1.5**（本卡的核心陷阱）。

    写成「+ 当日 c」时，这条会得到 3.0：成本线随分红积累上漂，与「我到底花多少
    买的」脱钩——比不换算更坏，因为它看起来仍在动。
    """
    pos = _seed_position(make_position)
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.0,
        amount=100,
        trade_date=_day(2026, 1, 5),
    )
    _txn(
        make_transaction,
        pos,
        txn_type='dividend_cash',
        quantity=0,
        price=0.0,
        amount=20,
        trade_date=_day(2026, 2, 5),
    )
    _txn(
        make_transaction,
        pos,
        txn_type='sell',
        quantity=40,
        price=1.2,
        amount=48,
        trade_date=_day(2026, 3, 5),
    )

    result = build_trade_timeline(
        db,
        symbol='004369',
        family_id=1,
        cum_dividends=_series([(date(2026, 1, 1), 1.5), (date(2026, 2, 5), 2.0)]),
    )

    line = result['cost_line'][-1]
    assert line['avg_cost_yuan'] == 1.0, '卖出按比例缩减，成本率守恒'
    assert line['avg_cost_acc_yuan'] == 2.5, 'offset 取买入日 1.5，不是卖出日 2.0'
    assert result['summary']['current_avg_cost_acc_yuan'] == 2.5


def test_add_buy_blends_offset_by_shares(db, make_position, make_transaction):
    """加仓在更高的分红日：offset 按份额加权（100 份 @1.5 + 100 份 @2.0 = 1.75）。"""
    pos = _seed_position(make_position)
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.0,
        amount=100,
        trade_date=_day(2026, 1, 5),
    )
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.0,
        amount=100,
        trade_date=_day(2026, 3, 5),
    )

    result = build_trade_timeline(
        db,
        symbol='004369',
        family_id=1,
        cum_dividends=_series([(date(2026, 1, 1), 1.5), (date(2026, 2, 1), 2.0)]),
    )

    line = result['cost_line'][-1]
    assert line['avg_cost_yuan'] == 1.0
    assert line['avg_cost_acc_yuan'] == 2.75, '1.0 + (1.5 + 2.0) / 2'


def test_no_dividend_is_identity(db, make_position, make_transaction):
    """无分红标的：累计口径与单位口径逐点相等（既有观感零变化）。"""
    pos = _seed_position(make_position)
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.0,
        amount=100,
        trade_date=_day(2026, 1, 5),
    )
    _txn(
        make_transaction,
        pos,
        txn_type='sell',
        quantity=40,
        price=1.2,
        amount=48,
        trade_date=_day(2026, 2, 5),
    )

    result = build_trade_timeline(db, symbol='004369', family_id=1, cum_dividends=None)

    assert result['cost_line'], '必须有成本线点，否则下面的逐点断言是空跑'
    for line in result['cost_line']:
        assert line['avg_cost_acc_yuan'] == line['avg_cost_yuan']
    for point in result['points']:
        assert point['price_acc_yuan'] == point['price_yuan']
    assert result['summary']['current_avg_cost_acc_yuan'] == result['summary']['current_avg_cost_yuan']


def test_clear_then_rebuild_takes_new_offset(db, make_position, make_transaction):
    """清仓归零，新一轮建仓取**新买入日**的累计分红（不续前轮 offset）。"""
    pos = _seed_position(make_position)
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.0,
        amount=100,
        trade_date=_day(2026, 1, 5),
    )
    _txn(
        make_transaction,
        pos,
        txn_type='sell',
        quantity=100,
        price=1.2,
        amount=120,
        trade_date=_day(2026, 2, 5),
    )
    _txn(
        make_transaction,
        pos,
        txn_type='buy',
        quantity=100,
        price=1.1,
        amount=110,
        trade_date=_day(2026, 3, 5),
    )

    result = build_trade_timeline(
        db,
        symbol='004369',
        family_id=1,
        cum_dividends=_series([(date(2026, 1, 1), 1.5), (date(2026, 2, 20), 2.2)]),
    )

    line = result['cost_line'][-1]
    assert line['avg_cost_yuan'] == 1.1
    assert line['avg_cost_acc_yuan'] == 3.3, '1.1 + 2.2（重建仓的买入日）'
