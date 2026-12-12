# -*- coding: utf-8 -*-
"""A 股交易日历唯一出口单测（#1217）。

核心是锁定「开盘日 ≠ 法定工作日」这一差异：调休补班的周末打工人要上班，
但沪深交易所休市，必须判为**非开盘日**。
"""

from datetime import date, timedelta

import pytest
from chinese_calendar import is_workday

import app.core.trading_calendar as tc
from app.core.trading_calendar import (
    CalendarCoverageError,
    calendar_coverage,
    calendar_covers,
    ensure_calendar_covers,
    is_trading_day,
    next_trading_day,
)
from app.core.utils import get_confirm_date


class TestTradingDayVsWorkday:
    def test_adjusted_weekend_is_not_trading_day(self):
        """调休补班的周六：是法定工作日，但交易所休市 → 不是开盘日。"""
        # 前提：确认 2026-10-10 确实是调休工作日（否则本用例失去意义）
        assert is_workday(date(2026, 10, 10)) is True
        assert is_trading_day(date(2026, 10, 10)) is False

    def test_all_2026_adjusted_weekends_are_closed(self):
        """2026 年 6 个调休补班周末，一律判休市。"""
        adjusted = [
            date(2026, 1, 4),
            date(2026, 2, 14),
            date(2026, 2, 28),
            date(2026, 5, 9),
            date(2026, 9, 20),
            date(2026, 10, 10),
        ]
        for d in adjusted:
            assert d.weekday() >= 5, f'{d} 应为一个周末'
            assert is_workday(d) is True, f'{d} 应为调休工作日'
            assert is_trading_day(d) is False, f'{d} 交易所休市，不应判为开盘日'

    def test_normal_weekday_is_trading_day(self):
        assert is_trading_day(date(2026, 8, 31)) is True  # 周一

    def test_holiday_weekday_is_not_trading_day(self):
        """法定节假日落在工作日 → 休市。"""
        assert is_trading_day(date(2026, 10, 1)) is False

    def test_normal_weekend_is_not_trading_day(self):
        assert is_trading_day(date(2026, 8, 30)) is False  # 周日


class TestNextTradingDay:
    def test_skips_adjusted_weekend(self):
        """2026-10-09(周五) 之后：跳过调休周六 10-10 与周日 10-11，落到 10-12(周一)。"""
        nxt = next_trading_day(date(2026, 10, 9))
        assert nxt == date(2026, 10, 12)
        assert nxt.weekday() < 5
        assert is_trading_day(nxt) is True

    def test_delta_two_for_qdii(self):
        """QDII T+2：连续推进两个开盘日。"""
        start = date(2026, 8, 31)  # 周一
        first = next_trading_day(start, delta_days=1)
        second = next_trading_day(start, delta_days=2)
        assert is_trading_day(first) is True
        assert is_trading_day(second) is True
        assert first < second

    def test_invalid_delta_raises(self):
        with pytest.raises(ValueError):
            next_trading_day(date(2026, 8, 31), delta_days=0)


class TestCalendarCoverage:
    """日历**覆盖年份**的显式判定（#2139 的 2027 陷阱）。

    背景：`chinese_calendar` 按年发布数据（1.11.0 覆盖 2004~2026，1.12.1 覆盖
    2004~2027），查未覆盖年份抛 `NotImplementedError`；旧实现一律吞掉并按休市
    处理 ⇒ 断档年份**整年**被判休市（调度整天跳过、收益日历整年显示休市）。
    本组用例锁住「覆盖不足时必须显式喊出来」。
    """

    def test_covers_today(self):
        assert calendar_covers(date.today()) is True

    def test_coverage_range_is_ordered(self):
        low, high = calendar_coverage()
        assert 2004 <= low <= high

    def test_does_not_cover_year_after_data(self):
        _, high = calendar_coverage()
        assert calendar_covers(date(high + 1, 6, 1)) is False

    def test_ensure_calendar_covers_raises_for_uncovered_year(self):
        _, high = calendar_coverage()
        with pytest.raises(CalendarCoverageError) as exc:
            ensure_calendar_covers(date(high + 1, 6, 1))
        assert '未覆盖' in str(exc.value)

    def test_ensure_calendar_covers_passes_for_covered_year(self):
        ensure_calendar_covers(date.today())

    def test_ensure_calendar_covers_respects_lookahead(self):
        """前瞻天数也算进去：跨年前一天开始就应报覆盖不足。"""
        _, high = calendar_coverage()
        with pytest.raises(CalendarCoverageError):
            ensure_calendar_covers(date(high, 12, 30), lookahead_days=5)

    def test_is_trading_day_stays_false_for_uncovered_year(self):
        """用户可见路径保持 fail-closed（判休市），但不再静默：异常在别处显式抛。"""
        _, high = calendar_coverage()
        assert is_trading_day(date(high + 1, 6, 1)) is False

    def test_next_trading_day_raises_calendar_error_not_scan_timeout(self):
        """未覆盖年份 ⇒ 立刻抛 CalendarCoverageError，而不是扫满 730 天后抛看不懂的 ValueError。"""
        _, high = calendar_coverage()
        with pytest.raises(CalendarCoverageError):
            next_trading_day(date(high + 1, 6, 1))


class TestCalendarCoverageWindow:
    """覆盖窗口必须够用到**下一个月**（#2139 复发的 CI 判据）。

    上游在每年 11 月前后发布次年数据；一旦漏掉，1 月 1 日零点起
    `is_trading_day` 对整年返回 False ⇒ 调度整天跳过、收益日历整年显示休市，
    而代码本身不会报错。这里把「断档」提前一个月变成红灯，窗口内不误伤：
    只要「今天 + 30 天」还在已覆盖年份内就不响。

    反向验证：把依赖退回 `chinese-calendar==1.11.0`（覆盖到 2026）后，
    本用例在 2026-12 起转红（30 天后进入 2027）。
    """

    def test_coverage_reaches_into_next_month(self):
        _, high = calendar_coverage()
        horizon = date.today() + timedelta(days=30)
        assert high >= horizon.year, (
            f'交易日历只覆盖到 {high} 年，但 30 天后（{horizon}）已进入 {horizon.year} 年：'
            f'请升级 chinese-calendar 到含 {horizon.year} 年节假日数据的版本'
            f'（或改用市场日历，见 #2139）'
        )


class TestNextTradingDayCoverageAccuracy:
    """覆盖判定只看**真实落点**，不按 delta_days*7 预估（#2139 误报）。

    旧写法 `ensure_calendar_covers(d + delta_days*7)` 在每年 12 月必误报：
    `2026-12-11 + 3 个交易日` 实际落到 12-16（覆盖范围内），预估却算成
    12-11+21 天 = 2027-01-01，凭空抛「未覆盖 2027」。后果是货基预估在年末
    整段降级成「未知金额」（`money_fund_pending` 捕 `CalendarCoverageError`）。
    """

    def test_short_delta_near_year_end_does_not_false_positive(self, monkeypatch):
        monkeypatch.setattr(tc, 'calendar_coverage', lambda: (2004, 2026))
        assert next_trading_day(date(2026, 12, 11), delta_days=3) == date(2026, 12, 16)

    def test_long_delta_that_really_crosses_still_raises(self, monkeypatch):
        """真跨到断档年份时必须照旧喊出来——修误报不能把真报也修掉。"""
        monkeypatch.setattr(tc, 'calendar_coverage', lambda: (2004, 2026))
        with pytest.raises(CalendarCoverageError) as exc:
            next_trading_day(date(2026, 12, 30), delta_days=3)
        assert '未覆盖 2027' in str(exc.value)

    def test_real_data_crosses_year_end(self):
        """升级到覆盖 2027 的数据后，真跨年顺延能算出 2027 的开盘日。"""
        _, high = calendar_coverage()
        if high < 2027:
            pytest.skip(f'当前日历只覆盖到 {high} 年，跨年用例不适用')
        # 2026-12-31(周四) → 2027-01-01 元旦休市、01-02/03 周末 → 01-04(周一)
        assert next_trading_day(date(2026, 12, 31)) == date(2027, 1, 4)
        assert is_trading_day(date(2027, 1, 4)) is True


class TestConfirmDateUsesTradingDay:
    def test_after_15_shifts_to_trading_day_not_workday(self):
        """15:00 后下单顺延：不能落到调休补班的周末。"""
        confirm = get_confirm_date(date(2026, 10, 9), fund_type='domestic', is_after_15=True)
        assert confirm.weekday() < 5, f'确认日 {confirm} 不应是周末'
        assert confirm != date(2026, 10, 10), '不应把调休补班的周六当作确认日'
        assert is_trading_day(confirm) is True

    def test_qdii_confirm_is_two_trading_days(self):
        confirm = get_confirm_date(date(2026, 8, 31), fund_type='qdii', is_after_15=False)
        assert is_trading_day(confirm) is True
        assert confirm == next_trading_day(date(2026, 8, 31), delta_days=2)
