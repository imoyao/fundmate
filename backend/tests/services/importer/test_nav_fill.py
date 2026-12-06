# -*- coding: utf-8 -*-
"""导入期「成交净值」取值口径（``importer/nav_fill``）。

用例来自真实数据：014330 确认日 2023-03-13 的两笔，份额反推成交净值 0.9316
对应的是 **03-10（周五）** 的净值，而不是确认日当天的 0.9345。场外基金 T 日
下单、T+1 确认，成交净值必然落在确认日**或之前**——按确认日精确查净值是错的。
"""

from datetime import date, timedelta
from decimal import Decimal

from app.domains.funds.models import DailyWorth
from app.services.importer.nav_fill import navs_on_or_before


def _seed(db, code: str, rows):
    for day, nav in rows:
        db.add(DailyWorth(fund_code=code, date=day, unit_nav=Decimal(nav), acc_nav=Decimal(nav)))
    db.commit()


def test_takes_last_trading_day_on_or_before_confirm_date(db):
    """确认日当天的净值必须被跳过，取它之前最近的那个交易日。"""
    _seed(
        db,
        '014330',
        [
            (date(2023, 3, 9), '0.9410'),
            (date(2023, 3, 10), '0.9316'),  # 实际成交净值（T 日，周五）
            (date(2023, 3, 13), '0.9345'),  # 确认日当天（T+1，周一）
        ],
    )

    hit = navs_on_or_before(db, ['014330'], date(2023, 3, 13))

    nav, nav_day = hit['014330']
    assert nav_day == date(2023, 3, 10)
    assert nav == Decimal('0.9316')


def test_excludes_confirm_date_itself(db):
    """确认日当天即便有净值也不取——那是 T+1 的净值，不是成交净值。"""
    _seed(db, '014330', [(date(2023, 3, 13), '0.9345'), (date(2023, 3, 14), '0.9249')])

    nav, nav_day = navs_on_or_before(db, ['014330'], date(2023, 3, 14))['014330']

    assert (nav_day, nav) == (date(2023, 3, 13), Decimal('0.9345'))


def test_gap_beyond_lag_window_returns_nothing(db):
    """数据缺口不许静默取到远期净值——超窗口就缺席，由调用方留空。"""
    _seed(db, '014330', [(date(2023, 1, 3), '1.0000')])

    hit = navs_on_or_before(db, ['014330'], date(2023, 3, 13), max_lag_days=10)

    assert hit == {}


def test_window_boundary_is_inclusive(db):
    """回看窗口按自然日闭区间：恰好落在边界上的净值仍算命中。"""
    target = date(2023, 3, 13)
    _seed(db, '014330', [(target - timedelta(days=10), '0.9500')])

    hit = navs_on_or_before(db, ['014330'], target, max_lag_days=10)

    assert hit['014330'][1] == target - timedelta(days=10)


def test_invalid_or_zero_nav_is_skipped(db):
    """净值为 NULL 或非正数时当作缺失，不拿脏数据去算份额。"""
    db.add(DailyWorth(fund_code='014330', date=date(2023, 3, 10), unit_nav=None, acc_nav=None))
    db.add(DailyWorth(fund_code='014330', date=date(2023, 3, 9), unit_nav=0, acc_nav=0))
    db.commit()

    assert navs_on_or_before(db, ['014330'], date(2023, 3, 13)) == {}


def test_multiple_funds_resolved_independently(db):
    """批量查询：各基金各取自己的最近交易日，互不串日期。"""
    _seed(db, '014330', [(date(2023, 3, 10), '0.9316')])
    _seed(db, '016600', [(date(2023, 3, 9), '2.6271')])

    hit = navs_on_or_before(db, ['014330', '016600'], date(2023, 3, 13))

    assert hit['014330'] == (Decimal('0.9316'), date(2023, 3, 10))
    assert hit['016600'] == (Decimal('2.6271'), date(2023, 3, 9))


def test_empty_inputs_return_empty(db):
    assert navs_on_or_before(db, [], date(2023, 3, 13)) == {}
    assert navs_on_or_before(db, ['014330'], None) == {}
