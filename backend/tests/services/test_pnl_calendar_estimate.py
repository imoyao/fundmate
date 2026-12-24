# -*- coding: utf-8 -*-
"""#2141 / #1752 pnl_calendar 预估回退测试。

锁定四件事：
1. 当日无官方净值 + 有估值行 → 当日行 estimated=True，盈亏按估值计算；
2. 当日有官方净值 → 官方优先，无 estimated 标记；
3. **窗口内**（今天往前 7 天）的历史日期也回退估值 —— #1752 起放宽（原为严格
   `date==today`）：否则「收盘后估值」在净值公布的第二天就凭空消失，用户看不到
   估值与实际的差距；
4. 窗口外的历史日期**不**回退（净值缺口该暴露就暴露，估值不兜底）。
"""

import datetime as dt
from unittest.mock import patch

import pytest

from app.domains.funds.models import DailyWorth, FundValuationDaily
from app.services.pnl.pnl_calendar import build_daily_pnl_series

# 固定"今天"为 2026-10-14（周三），确保是交易日
TODAY = dt.date(2026, 10, 14)
TODAY_DT = dt.datetime(2026, 10, 14, 15, 0, 0)


def _seed_position(db, make_position, make_transaction, symbol='000001'):
    """建仓：d1 买入 1000 份 @1.0"""
    d1 = dt.date(2026, 10, 12)  # 周一
    pos = make_position(
        symbol=symbol,
        name='测试基金',
        quantity=1000,
        avg_price=1.0,
        asset_type='fund',
        account_name='测试账户',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol=symbol,
    )
    return pos


def _seed_nav(db, code, day, nav):
    db.add(DailyWorth(fund_code=code, date=day, unit_nav=nav))
    db.commit()


def _seed_estimate(db, code, day, nav='1.0500'):
    db.add(
        FundValuationDaily(
            fund_code=code,
            est_date=day,
            estimated_nav=nav,
            change_pct='5.00',
            source='tiantian_gsz',
            source_time=f'{day.isoformat()} 15:00',
            status='estimated',
        )
    )
    db.commit()


def _row_of(result, day_str):
    return next((d for d in result['days'] if d['date'] == day_str), None)


class TestEstimateFallback:
    def test_today_no_official_nav_uses_estimate(self, db, make_position, make_transaction):
        """当日无官方净值 + 有估值行 → estimated=True，盈亏按估值算"""
        _seed_position(db, make_position, make_transaction)
        _seed_nav(db, '000001', dt.date(2026, 10, 12), 1.0)
        _seed_estimate(db, '000001', TODAY, nav='1.0500')

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(
                db,
                family_id=1,
                start_date='2026-10-12',
                end_date=TODAY.isoformat(),
            )

        row = _row_of(result, TODAY.isoformat())
        assert row is not None, '今日行应存在'
        assert row.get('estimated') is True, f'应带 estimated 标记，实际 {row}'
        # 盈亏 = (1.05 - 1.0) × 1000 = 50 元（估算）
        assert row['daily_pnl'] == pytest.approx(50.0, abs=0.01), f'盈亏应≈50，实际 {row["daily_pnl"]}'

    def test_today_official_nav_wins(self, db, make_position, make_transaction):
        """当日有官方净值 → 官方优先，无 estimated 标记"""
        _seed_position(db, make_position, make_transaction)
        _seed_nav(db, '000001', dt.date(2026, 10, 12), 1.0)
        _seed_nav(db, '000001', TODAY, 1.03)
        _seed_estimate(db, '000001', TODAY, nav='1.0500')

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(
                db,
                family_id=1,
                start_date='2026-10-12',
                end_date=TODAY.isoformat(),
            )

        row = _row_of(result, TODAY.isoformat())
        assert row is not None
        assert not row.get('estimated'), f'官方净值存在时不应有 estimated，实际 {row}'
        # 盈亏 = (1.03 - 1.0) × 1000 = 30 元（官方）
        assert row['daily_pnl'] == pytest.approx(30.0, abs=0.01), f'应按官方净值算，实际 {row["daily_pnl"]}'

    def test_historical_estimate_used_within_window(self, db, make_position, make_transaction):
        """#1752：窗口内（今天往前 7 天）的历史日期也回退估值，徽标仍在。

        旧口径是严格 `date==today` ⇒ 净值一公布（D+1）估值就消失，用户看不到
        「估值 vs 实际」的差距。
        """
        hist_day = dt.date(2026, 10, 13)  # 周二（昨天，在 7 天窗口内）
        _seed_position(db, make_position, make_transaction)
        _seed_nav(db, '000001', dt.date(2026, 10, 12), 1.0)
        _seed_estimate(db, '000001', hist_day, nav='1.1000')

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(
                db,
                family_id=1,
                start_date='2026-10-12',
                end_date=TODAY.isoformat(),
            )

        hist_row = _row_of(result, hist_day.isoformat())
        assert hist_row is not None
        assert hist_row.get('estimated') is True, f'窗口内历史日应带 estimated，实际 {hist_row}'
        assert hist_row['daily_pnl'] == pytest.approx(100.0, abs=0.01)

    def test_historical_estimate_outside_window_not_used(self, db, make_position, make_transaction):
        """窗口外的历史日期不回退估值（净值缺口该暴露，不拿估值兜底）。"""
        old_day = TODAY - dt.timedelta(days=30)
        pos = make_position(
            symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund', account_name='测试账户'
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=old_day - dt.timedelta(days=1),
            symbol='000001',
        )
        _seed_nav(db, '000001', old_day - dt.timedelta(days=1), 1.0)
        _seed_estimate(db, '000001', old_day, nav='1.1000')

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(
                db,
                family_id=1,
                start_date=(old_day - dt.timedelta(days=1)).isoformat(),
                end_date=old_day.isoformat(),
            )

        row = _row_of(result, old_day.isoformat())
        assert row is not None
        assert not row.get('estimated'), f'窗口外不应有 estimated，实际 {row}'

    def test_historical_range_no_estimate_query(self, db, make_position, make_transaction):
        """区间不含今日（end < today）→ 不发估值查询，不产生 estimated"""
        _seed_position(db, make_position, make_transaction)
        _seed_nav(db, '000001', dt.date(2026, 10, 12), 1.0)
        _seed_nav(db, '000001', dt.date(2026, 10, 13), 1.02)
        _seed_estimate(db, '000001', TODAY, nav='1.0500')

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(
                db,
                family_id=1,
                start_date='2026-10-12',
                end_date='2026-10-13',
            )

        for row in result['days']:
            assert not row.get('estimated'), f'区间不含今日时不应有 estimated，实际 {row}'


# ── #1752：估值口径的当日盈亏（`estimated_pnl`，估值 vs 实际对照）────────────


class TestEstimatedPnlCompare:
    def test_官方净值到位后估值口径仍在(self, db, make_position, make_transaction):
        """官方净值到位（`daily_pnl` 用官方）⇒ `estimated_pnl` 仍保留（用户要的对照）。"""
        d0 = dt.date(2026, 10, 12)
        d1 = dt.date(2026, 10, 13)
        pos = make_position(
            symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund', account_name='测试账户'
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=d0,
            symbol='000001',
        )
        _seed_nav(db, '000001', d0, 1.0)
        _seed_nav(db, '000001', d1, 1.03)  # 官方 +3%
        _seed_estimate(db, '000001', d1, nav='1.0500')  # 估值 +5%

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(db, 1, d0.isoformat(), TODAY.isoformat())

        row = _row_of(result, d1.isoformat())
        assert row['daily_pnl'] == pytest.approx(30.0, abs=0.01), '官方净值优先'
        assert row['estimated_pnl'] == pytest.approx(50.0, abs=0.01), '估值口径仍在（估值 vs 实际）'
        # `estimated` 只在「当日真的用上了估值」时为真 —— 本例用的是官方值
        assert not row.get('estimated')

    def test_无估值的日子不出estimated_pnl(self, db, make_position, make_transaction):
        """没估值行的日子不输出 `estimated_pnl`（不填 0）。"""
        d0 = dt.date(2026, 10, 12)
        d1 = dt.date(2026, 10, 13)
        pos = make_position(
            symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund', account_name='测试账户'
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=d0,
            symbol='000001',
        )
        _seed_nav(db, '000001', d0, 1.0)
        _seed_nav(db, '000001', d1, 1.03)

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(db, 1, d0.isoformat(), d1.isoformat())

        row = _row_of(result, d1.isoformat())
        assert 'estimated_pnl' not in row, f'无估值时不该有这个键，实际 {row}'

    def test_估值缺官方时两者同值(self, db, make_position, make_transaction):
        """官方净值还没出 ⇒ `daily_pnl` 本身就是估值算的 ⇒ 两者相等。"""
        d0 = dt.date(2026, 10, 12)
        pos = make_position(
            symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund', account_name='测试账户'
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=d0,
            symbol='000001',
        )
        _seed_nav(db, '000001', d0, 1.0)
        _seed_estimate(db, '000001', TODAY, nav='1.0500')

        with patch('app.services.pnl.pnl_calendar.now_shanghai', return_value=TODAY_DT):
            result = build_daily_pnl_series(db, 1, d0.isoformat(), TODAY.isoformat())

        row = _row_of(result, TODAY.isoformat())
        assert row.get('estimated') is True
        assert row['daily_pnl'] == pytest.approx(50.0, abs=0.01)
        assert row['estimated_pnl'] == pytest.approx(50.0, abs=0.01)
