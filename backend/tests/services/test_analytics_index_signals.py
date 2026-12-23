# -*- coding: utf-8 -*-
"""#1944 指数衍生信号（ERP + 定投回测）：口径 / 边界 / 防未来函数 / 缺数降级。

纯函数用合成序列断言；阈值按 ``analytics/index_signals.py`` 的常量取，改阈值即红。
"""

from __future__ import annotations

from datetime import date, timedelta

from app.services.analytics.index_signals import (
    DCA_HIGH_PERCENTILE,
    DCA_LOW_PERCENTILE,
    DCA_MULTIPLIER_HIGH,
    DCA_MULTIPLIER_LOW,
    DCA_MULTIPLIER_MID,
    MIN_DCA_MONTHS,
    MIN_ERP_POINTS,
    build_erp_series,
    dca_backtest,
    dca_multiplier,
    erp_signal,
    monthly_first_trading_days,
)


def _pe_series(points: int, base: float = 10.0, step: float = 0.5) -> list[tuple[date, float]]:
    """月频 PE：第 i 个月 = base + i*step（递增 → 分位接近 100）。"""
    start = date(2022, 1, 1)
    return [(start + timedelta(days=30 * i), base + i * step) for i in range(points)]


def _yield_series(points: int = 200, value: float = 2.5) -> list[tuple[date, float]]:
    start = date(2022, 1, 1)
    return [(start + timedelta(days=i), value) for i in range(points)]


def _daily_series(days: int = 400, start_close: float = 100.0, growth: float = 1.0005) -> list[tuple[date, float]]:
    start = date(2022, 1, 3)
    out = []
    value = start_close
    for i in range(days):
        value *= growth
        out.append((start + timedelta(days=i), round(value, 4)))
    return out


class TestErpSeries:
    def test_aligns_yield_on_or_before_pe_date(self):
        pe = [(date(2024, 1, 31), 10.0)]
        y = [(date(2024, 1, 30), 2.0), (date(2024, 2, 1), 9.0)]
        series = build_erp_series(pe, y)
        assert len(series) == 1
        # 1/10*100 = 10 - 2.0（1月30那条，不是2月1那条）
        assert series[0][1] == 8.0

    def test_skips_point_before_yield_series_start(self):
        pe = [(date(2020, 1, 1), 10.0), (date(2024, 1, 31), 10.0)]
        y = [(date(2022, 1, 1), 2.0)]
        series = build_erp_series(pe, y)
        assert [d for d, _ in series] == [date(2024, 1, 31)]

    def test_invalid_pe_and_zero_yield_dropped(self):
        pe = [(date(2024, 1, 31), 0.0), (date(2024, 2, 29), -5.0), (date(2024, 3, 31), 20.0)]
        y = [(date(2024, 1, 1), 2.0), (date(2024, 2, 1), 0.0)]
        series = build_erp_series(pe, y)
        assert series == [(date(2024, 3, 31), 3.0)]


class TestErpSignal:
    def test_insufficient_pe_points_unavailable(self):
        block = erp_signal(_pe_series(MIN_ERP_POINTS - 1), _yield_series())
        assert block['available'] is False
        assert block['erp_pct'] is None and block['percentile'] is None
        assert block['reason']

    def test_no_pe_baseline_reason(self):
        block = erp_signal([], _yield_series())
        assert block['available'] is False
        assert 'PE' in block['reason']

    def test_no_yield_series_reason(self):
        block = erp_signal(_pe_series(24), [])
        assert block['available'] is False
        assert '国债' in block['reason']

    def test_available_with_percentile_and_envelope_keys(self):
        block = erp_signal(_pe_series(24), _yield_series())
        assert block['available'] is True
        assert block['reason'] is None
        for key in ('source', 'as_of', 'age_note', 'caveats'):
            assert block[key]
        # 最新 PE 最高 → 1/PE 最小 → ERP 最低 → 分位接近 0
        assert block['percentile'] < 10
        assert block['sample_points'] == 24


class TestMultiplier:
    def test_boundaries(self):
        assert dca_multiplier(DCA_LOW_PERCENTILE - 0.1) == DCA_MULTIPLIER_LOW
        assert dca_multiplier(DCA_LOW_PERCENTILE) == DCA_MULTIPLIER_MID
        assert dca_multiplier(DCA_HIGH_PERCENTILE) == DCA_MULTIPLIER_MID
        assert dca_multiplier(DCA_HIGH_PERCENTILE + 0.1) == DCA_MULTIPLIER_HIGH

    def test_none_percentile_returns_none(self):
        assert dca_multiplier(None) is None


class TestMonthlyFirstTradingDay:
    def test_picks_first_day_per_month(self):
        rows = [
            (date(2024, 1, 15), 1.0),
            (date(2024, 1, 31), 2.0),
            (date(2024, 2, 2), 3.0),
            (date(2024, 2, 29), 4.0),
        ]
        picked = monthly_first_trading_days(rows)
        assert picked == [(date(2024, 1, 15), 1.0), (date(2024, 2, 2), 3.0)]


class TestDcaBacktest:
    def test_insufficient_months_unavailable(self):
        pe = _pe_series(MIN_ERP_POINTS + 2)
        px = _daily_series(90)  # 约 3 个月
        block = dca_backtest(pe, px)
        assert block['available'] is False
        assert block['reason']

    def test_no_price_series_reason(self):
        block = dca_backtest(_pe_series(24), [])
        assert block['available'] is False
        assert '日线' in block['reason']

    def test_insufficient_pe_reason(self):
        block = dca_backtest(_pe_series(MIN_ERP_POINTS - 1), _daily_series(400))
        assert block['available'] is False
        assert 'PE' in block['reason']

    def test_no_future_function_percentile(self):
        """分位只用「当日及之前」的 PE 历史：后段补一个极端点，前面月份的分位不变。"""
        from app.services.analytics.index_signals import _month_rows

        pe = _pe_series(20)
        px = _daily_series(700, growth=1.0003)
        rows = _month_rows(pe, px)
        # 后面补一个 999 的极端 PE（未来数据）——已算出的前面各期分位必须一字不变
        future_day = pe[-1][0] + timedelta(days=400)
        rows_after = _month_rows(pe + [(future_day, 999.0)], px)
        before = [r for r in rows if r['date'] < future_day]
        assert before == [r for r in rows_after if r['date'] < future_day]
        # 且「当日」只用 ≤ 当日的历史：当月那期分位 ≠ 用全序列算的分位
        assert rows[0]['percentile'] is None  # 首月历史不足 12 点 → 不分档

    def test_available_structure_and_flat_vs_tiered(self):
        pe = _pe_series(24)
        px = _daily_series(800, growth=1.0002)
        block = dca_backtest(pe, px)
        assert block['available'] is True
        assert block['months'] >= MIN_DCA_MONTHS
        for key in ('flat', 'tiered'):
            assert set(block[key]) == {'invested', 'final_value', 'return_pct'}
        # 低分位期数越多 → 定额组投入越少，但两组收益百分比都是数字
        assert block['flat']['invested'] > 0
        assert block['tiered']['invested'] > 0
        assert block['multiplier_rule']['low_percentile'] == DCA_LOW_PERCENTILE
        assert block['caveats']
