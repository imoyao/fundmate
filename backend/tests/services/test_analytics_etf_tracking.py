# -*- coding: utf-8 -*-
"""#1944 ETF 跟踪偏离三层拆解：三层可加 / 共同交易日 / 缺费率降级 / 缺序列降级。

口径锚点：``场内价偏离 = 费率拖累 + 残差 + 折溢价扰动``（三层可加）。
"""

from __future__ import annotations

from datetime import date, timedelta

from app.services.analytics.etf_tracking import (
    DAYS_PER_YEAR,
    MIN_COMMON_DAYS,
    feeder_cost_gap,
    nav_points_from_growth,
    premium_rate,
    tracking_decomposition,
)


def _series(days: int, *, start: date = date(2024, 1, 2), growth: float = 1.0004) -> list[tuple[date, float]]:
    out, value = [], 100.0
    for i in range(days):
        value *= growth
        out.append((start + timedelta(days=i), round(value, 6)))
    return out


class TestTrackingDecomposition:
    def test_insufficient_common_days_unavailable(self):
        block = tracking_decomposition(_series(MIN_COMMON_DAYS - 1), _series(MIN_COMMON_DAYS - 1), None, 0.5)
        assert block['available'] is False
        assert block['reason'] and '共同交易日' in block['reason']
        assert block['total_deviation_pp'] is None

    def test_three_layers_add_up(self):
        # 净值年化增长 10%，指数 12% → 净值偏离 = -2%；区间 1 年、费率 0.6% → 拖累 -0.6%
        days = 366
        nav = _series(days, growth=1.10 ** (1 / days))
        idx = _series(days, growth=1.12 ** (1 / days))
        price = _series(days, growth=1.105 ** (1 / days))
        block = tracking_decomposition(nav, idx, price, 0.6)
        assert block['available'] is True
        span = (nav[-1][0] - nav[0][0]).days
        assert block['days'] == span
        fee_drag = round(-0.6 * span / DAYS_PER_YEAR, 2)
        assert block['fee_drag_pp'] == fee_drag
        # 三层可加：总偏离 = 费率拖累 + 残差 + 折溢价扰动（允许四舍五入误差 ≤ 0.05pp）
        parts = block['fee_drag_pp'] + block['residual_pp'] + block['premium_noise_pp']
        assert abs(parts - block['total_deviation_pp']) <= 0.05

    def test_missing_fee_null_fee_and_residual(self):
        block = tracking_decomposition(_series(120), _series(120), None, None)
        assert block['available'] is True
        assert block['fee_drag_pp'] is None and block['residual_pp'] is None
        assert '费率' in (block['reason'] or '')

    def test_missing_price_no_premium_noise(self):
        block = tracking_decomposition(_series(120), _series(120), None, 0.6)
        assert block['total_deviation_pp'] is None
        assert block['premium_noise_pp'] is None
        assert block['nav_deviation_pp'] is not None

    def test_common_dates_intersection_used(self):
        """不相交日期不让区间拉长：只用共同交易日。"""
        nav = _series(100)
        idx = _series(100, start=date(2024, 2, 1))  # 起点晚一个月
        block = tracking_decomposition(nav, idx, None, 0.6)
        assert block['available'] is True
        assert block['start_date'] >= '2024-02-01'

    def test_caveats_always_present(self):
        block = tracking_decomposition([], [], None, None)
        assert block['caveats']


class TestNavPointsFromGrowth:
    def test_compound_growth(self):
        rows = [
            (date(2024, 1, 2), 1.0),
            (date(2024, 1, 3), -1.0),
            (date(2024, 1, 4), 2.0),
        ]
        points = nav_points_from_growth(rows)
        assert len(points) == 3
        expected = 1.0 * 1.01 * 0.99 * 1.02
        assert abs(points[-1][1] - expected) < 1e-6

    def test_skips_none_growth(self):
        points = nav_points_from_growth([(date(2024, 1, 2), None), (date(2024, 1, 3), 1.0)])
        assert len(points) == 1


class TestPremiumRate:
    def test_basic(self):
        assert premium_rate(1.01, 1.0) == 1.0

    def test_missing_or_non_positive_returns_none(self):
        assert premium_rate(None, 1.0) is None
        assert premium_rate(1.0, None) is None
        assert premium_rate(0.0, 1.0) is None
        assert premium_rate(1.0, -1.0) is None


class TestFeederCostGap:
    def test_gap_computed(self):
        block = feeder_cost_gap(0.6, 0.2)
        assert block['available'] is True
        assert block['fee_gap_pp'] == 0.4

    def test_missing_fee_unavailable(self):
        block = feeder_cost_gap(None, 0.2)
        assert block['available'] is False
        assert block['fee_gap_pp'] is None
        assert block['reason']
