# -*- coding: utf-8 -*-
"""`FundService._persist_navs` 的落库口径：累计净值只写真实值。

历史实现把 `acc_nav` 写成 `unit_nav`（两列恒等）：只拿得到单位净值时被迫「编」一个
累计净值，分红过的基金因此把分红算成没发生——`NavService.get_navs_at_or_before`
明确「区间涨跌幅优先取 acc_nav」，拿等于 unit 的值去算等于系统性算低
（本机 006717 实测 `unit 1.3318 / acc 1.3818`）。

锁三件事：
1. 没有真实累计净值 ⇒ 新行 `acc_nav` 为 NULL（诚实缺值），**不是** unit 的副本；
2. 已有行的 `acc_nav` 不会被「这次没有 acc」冲掉（保住之前抓到的真实值）；
3. 给了真实 acc ⇒ 两列分别落库。
"""

from datetime import date
from decimal import Decimal

from app.domains.funds.models import DailyWorth
from app.services.fund.fund_service import FundService

DAY = date(2026, 12, 18)
CODE = '006717'


def _row(db):
    return db.query(DailyWorth).filter_by(fund_code=CODE, date=DAY).one_or_none()


def test_new_row_without_acc_keeps_null(db):
    """新行 + 无累计净值 ⇒ acc_nav 为 NULL，绝不写成 unit（这是 006717 的老口径错误）。"""
    FundService._persist_navs({CODE: Decimal('1.3318')}, DAY)

    row = db.query(DailyWorth).filter_by(fund_code=CODE, date=DAY).one()
    assert float(row.unit_nav) == 1.3318
    assert row.acc_nav is None, '「不知道累计净值」应写 NULL，而不是复制单位净值'


def test_new_row_with_acc_writes_both(db):
    """给了真实累计净值 ⇒ 两列各写各的。"""
    FundService._persist_navs({CODE: Decimal('1.3318')}, DAY, {CODE: Decimal('1.3818')})

    row = db.query(DailyWorth).filter_by(fund_code=CODE, date=DAY).one()
    assert float(row.unit_nav) == 1.3318
    assert float(row.acc_nav) == 1.3818


def test_existing_acc_is_not_overwritten_by_missing_acc(db):
    """已有行：这次拿不到 acc ⇒ 保住原值；只更新 unit。"""
    from app.core.database import get_session

    with get_session() as s:
        s.add(DailyWorth(fund_code=CODE, date=DAY, unit_nav=Decimal('1.3318'), acc_nav=Decimal('1.3818')))
        s.commit()

    FundService._persist_navs({CODE: Decimal('1.3400')}, DAY)

    row = db.query(DailyWorth).filter_by(fund_code=CODE, date=DAY).one()
    assert float(row.unit_nav) == 1.34
    assert float(row.acc_nav) == 1.3818, 'acc_nav 不得被「这次没有 acc」冲掉'


def test_existing_acc_is_updated_when_real_value_given(db):
    """已有行：给了真实 acc ⇒ 更新为真实值（不是 unit 的副本）。"""
    from app.core.database import get_session

    with get_session() as s:
        s.add(DailyWorth(fund_code=CODE, date=DAY, unit_nav=Decimal('1.3318'), acc_nav=Decimal('1.3318')))
        s.commit()

    FundService._persist_navs({CODE: Decimal('1.3400')}, DAY, {CODE: Decimal('1.3900')})

    row = db.query(DailyWorth).filter_by(fund_code=CODE, date=DAY).one()
    assert float(row.unit_nav) == 1.34
    assert float(row.acc_nav) == 1.39
