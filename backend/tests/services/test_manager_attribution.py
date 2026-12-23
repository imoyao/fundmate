# -*- coding: utf-8 -*-
"""三因子回归与风格象限（`manager_attribution`）离线单测。

三条最贵的判据：

1. **风格腿要减股息漂移**：存的是价格指数，价值腿股息高，价差偏成长约 4pct/年；
   不减的话 α 被系统性压低（压低幅度 = β_style × 漂移）。
2. **α 的「显著」与「为正」是两个条件**：只看 t 值会把显著为负的也算进来。
3. **象限只统计四条腿都齐的月份**：缺腿归错象限比缺一格更糟。
"""

from datetime import date, timedelta

import numpy as np
import pytest

from app.services.manager.manager_attribution import (
    ALPHA_T_SIGNIFICANT,
    FACTOR_MARKET,
    FACTOR_SIZE,
    FACTOR_STYLE,
    QUADRANT_GROWTH_LARGE,
    QUADRANT_GROWTH_SMALL,
    QUADRANT_ORDER,
    QUADRANT_VALUE_LARGE,
    QUADRANT_VALUE_SMALL,
    STYLE_DIV_DRIFT_ANNUAL,
    TRADING_DAYS_PER_YEAR,
    build_factor_legs,
    factor_regression,
    quadrant_matrix,
)


def _dates(n, start=date(2024, 1, 1)):
    return [start + timedelta(days=i) for i in range(n)]


def _series(values, dates=None):
    dates = dates or _dates(len(values))
    return {d: float(v) for d, v in zip(dates, values)}


class TestFactorRegression:
    def test_recovers_known_coefficients(self):
        """合成三因子数据能反解出设定系数——回归接错方向时这条会红。"""
        rng = np.random.default_rng(7)
        n = 600
        dates = _dates(n)
        m = rng.normal(0.0004, 0.01, n)
        s = rng.normal(0.0002, 0.008, n)
        z = rng.normal(0.0, 0.007, n)
        noise = rng.normal(0, 0.001, n)
        a_true, b_m, b_s, b_z = 0.0006, 0.85, 0.45, 0.30
        y = a_true + b_m * m + b_s * s + b_z * z + noise

        reg = factor_regression(
            _series(y, dates),
            {FACTOR_MARKET: _series(m, dates), FACTOR_SIZE: _series(s, dates), FACTOR_STYLE: _series(z, dates)},
        )
        assert reg.betas[FACTOR_MARKET] == pytest.approx(b_m, abs=0.02)
        assert reg.betas[FACTOR_SIZE] == pytest.approx(b_s, abs=0.02)
        assert reg.betas[FACTOR_STYLE] == pytest.approx(b_z, abs=0.02)
        assert reg.alpha_daily == pytest.approx(a_true, abs=1e-4)
        # 年化必须与「估计出来的日 α」严格同源，而不是与设定真值比较——
        # 拿真值比会把估计误差混进这条断言，红的其实是别的东西
        assert reg.alpha_annual == pytest.approx(reg.alpha_daily * TRADING_DAYS_PER_YEAR, rel=1e-9)
        assert reg.n == n
        assert reg.sample_short is False
        assert reg.r2 > 0.9

    def test_significance_requires_positive_alpha(self):
        """显著为负的 α 不能算「显著」（`significant` 同时要求 t 达标与 α 为正）。"""
        rng = np.random.default_rng(11)
        n = 400
        dates = _dates(n)
        m = rng.normal(0, 0.01, n)
        y = -0.002 + 1.0 * m + rng.normal(0, 0.0005, n)  # 每日 −0.2%，噪声极小 ⇒ t 很负
        reg = factor_regression(_series(y, dates), {FACTOR_MARKET: _series(m, dates)})
        assert reg.alpha_t is not None and reg.alpha_t < -ALPHA_T_SIGNIFICANT
        assert reg.significant is False

    def test_short_sample_flagged(self):
        rng = np.random.default_rng(3)
        n = 100
        dates = _dates(n)
        m = rng.normal(0, 0.01, n)
        y = 0.001 + m + rng.normal(0, 0.001, n)
        reg = factor_regression(_series(y, dates), {FACTOR_MARKET: _series(m, dates)})
        assert reg.n == 100
        assert reg.sample_short is True

    def test_missing_factor_key_returns_empty(self):
        reg = factor_regression(_series([0.01] * 10), {})
        assert reg.alpha_daily is None
        assert reg.n == 0

    def test_only_common_dates_used(self):
        """因子缺日期的那些天必须剔除，不能用 0 补齐。"""
        dates = _dates(400)
        m = {d: 0.001 for d in dates[:-10]}  # 最后 10 天缺
        y = {d: 0.002 for d in dates}
        reg = factor_regression(y, {FACTOR_MARKET: m})
        assert reg.n == 390


class TestBuildFactorLegs:
    def test_style_leg_subtracts_dividend_drift(self):
        """风格腿 = 成长 − 价值 − 漂移/244；不减漂移会让 α 系统性偏低。"""
        d = date(2024, 1, 2)
        legs = build_factor_legs(
            market={d: 0.0},
            growth={d: 0.01},
            value={d: 0.01},
            small={d: 0.0},
        )
        expected = -STYLE_DIV_DRIFT_ANNUAL / TRADING_DAYS_PER_YEAR
        assert legs[FACTOR_STYLE][d] == pytest.approx(expected)

    def test_style_drift_configurable(self):
        d = date(2024, 1, 2)
        legs = build_factor_legs(
            market={d: 0.0}, growth={d: 0.0}, value={d: 0.0}, small={d: 0.0}, style_div_drift_annual=0.0
        )
        assert legs[FACTOR_STYLE][d] == pytest.approx(0.0)

    def test_size_leg_is_excess_over_market(self):
        d = date(2024, 1, 2)
        legs = build_factor_legs(market={d: 0.01}, growth={d: 0.0}, value={d: 0.0}, small={d: 0.03})
        assert legs[FACTOR_SIZE][d] == pytest.approx(0.02)

    def test_dates_missing_base_are_dropped(self):
        d1, d2 = date(2024, 1, 2), date(2024, 1, 3)
        legs = build_factor_legs(
            market={d1: 0.01}, growth={d1: 0.0, d2: 0.0}, value={d1: 0.0, d2: 0.0}, small={d1: 0.02, d2: 0.02}
        )
        assert d2 not in legs[FACTOR_SIZE]
        assert d2 in legs[FACTOR_STYLE]


class TestQuadrantMatrix:
    def _build(self, months):
        """months = [(style_leg 月涨幅, size_leg 月涨幅, 基金月超额)]，每月 1 天（简化）。"""
        fund, market, style, size = {}, {}, {}, {}
        day = date(2024, 1, 31)
        for i, (s, z, ex) in enumerate(months):
            d = date(2024 + (i // 12), (i % 12) + 1, 28)
            fund[d] = ex
            market[d] = 0.0
            style[d] = s
            size[d] = z
        return quadrant_matrix(fund, market, style, size)

    def test_classification_and_stats(self):
        res = self._build(
            [
                (0.05, 0.03, 0.02),  # 成长+小盘，超额 +2%
                (0.04, 0.02, 0.01),  # 成长+小盘
                (-0.03, 0.01, -0.01),  # 价值+小盘
                (-0.02, -0.04, 0.005),  # 价值+大盘
            ]
        )
        cells = {c.key: c for c in res.cells}
        assert cells[QUADRANT_GROWTH_SMALL].months == 2
        assert cells[QUADRANT_GROWTH_SMALL].mean_excess == pytest.approx(0.015)
        assert cells[QUADRANT_GROWTH_SMALL].win_rate == pytest.approx(1.0)
        assert cells[QUADRANT_VALUE_SMALL].months == 1
        assert cells[QUADRANT_VALUE_SMALL].mean_excess == pytest.approx(-0.01)
        assert cells[QUADRANT_VALUE_LARGE].months == 1
        assert cells[QUADRANT_GROWTH_LARGE].months == 0
        assert cells[QUADRANT_GROWTH_LARGE].mean_excess is None
        assert res.total_months == 4
        assert [c.key for c in res.cells] == list(QUADRANT_ORDER)

    def test_month_missing_a_leg_is_unclassified(self):
        """缺任何一条腿的月份不进任何象限（`unclassified_months` 必须暴露）。"""
        d1, d2 = date(2024, 1, 28), date(2024, 2, 28)
        fund = {d1: 0.01, d2: 0.01}
        market = {d1: 0.0, d2: 0.0}
        style = {d1: 0.05}  # d2 缺
        size = {d1: 0.05, d2: 0.05}
        res = quadrant_matrix(fund, market, style, size)
        assert res.total_months == 1
        assert res.unclassified_months == 1

    def test_monthly_return_is_compounded(self):
        """月内日收益必须复合，不是累加——累加会高估波动。"""
        d1, d2 = date(2024, 1, 30), date(2024, 1, 31)
        fund = {d1: 0.10, d2: 0.10}
        market = {d1: 0.0, d2: 0.0}
        style = {d1: 0.05, d2: 0.0}
        size = {d1: 0.05, d2: 0.0}
        res = quadrant_matrix(fund, market, style, size)
        cell = {c.key: c for c in res.cells}[QUADRANT_GROWTH_SMALL]
        assert cell.mean_excess == pytest.approx(0.21)  # 1.1*1.1-1，不是 0.20
