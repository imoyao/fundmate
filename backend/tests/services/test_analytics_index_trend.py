# -*- coding: utf-8 -*-
"""#1944 余项：指数趋势位置（区间动量 + 均线偏离）纯函数。

断言点：均线定义、样本不足不缩窗口、偏离符号、动量与 index-returns 同一算法、
空序列降级、缺数不补 0。
"""

from __future__ import annotations

from datetime import date, timedelta

from app.services.analytics.index_trend import (
    MA_WINDOWS,
    MOMENTUM_WINDOWS,
    build_trend_position,
)


def _series(days: int, start_close: float = 100.0, step: float = 1.0) -> list[tuple[date, float]]:
    start = date(2024, 1, 2)
    return [(start + timedelta(days=i), start_close + i * step) for i in range(days)]


def _ma(block, window):
    return next(row for row in block['ma'] if row['window'] == window)


class TestEnvelope:
    def test_empty_series_unavailable_with_reason(self):
        block = build_trend_position([])
        assert block['available'] is False
        assert block['reason']
        assert block['as_of'] is None
        for key in ('source', 'age_note', 'caveats'):
            assert block[key]
        # 动量全 None、三行均线各带原因（不摆空壳数字）
        assert set(block['momentum']) == {k for k, _m in MOMENTUM_WINDOWS}
        assert all(v is None for v in block['momentum'].values())
        assert all(row['available'] is False and row['reason'] for row in block['ma'])

    def test_only_ma_rows_given_for_declared_windows(self):
        block = build_trend_position(_series(200))
        assert [row['window'] for row in block['ma']] == list(MA_WINDOWS)

    def test_short_series_unavailable_not_fake_ma(self):
        block = build_trend_position(_series(10))
        assert block['available'] is False
        assert '样本不足' in block['reason']
        assert all(row['ma'] is None and row['deviation_pct'] is None for row in block['ma'])


class TestMa:
    def test_ma_is_simple_mean_of_last_n_closes(self):
        series = _series(200)  # close = 100 + i
        block = build_trend_position(series)
        closes = [c for _d, c in series]
        row = _ma(block, 20)
        expected = sum(closes[-20:]) / 20
        assert row['ma'] == round(expected, 4)
        assert row['available'] is True

    def test_deviation_sign_and_value(self):
        # 单调上涨 → 最新价在均线上方 → 偏离为正
        rising = build_trend_position(_series(200))
        assert _ma(rising, 20)['deviation_pct'] > 0
        # 单调下跌 → 最新价在均线下方 → 偏离为负
        falling = build_trend_position(_series(200, start_close=1000.0, step=-1.0))
        assert _ma(falling, 20)['deviation_pct'] < 0

    def test_window_not_shortened_when_sample_insufficient(self):
        block = build_trend_position(_series(60))
        assert _ma(block, 20)['available'] is True
        assert _ma(block, 60)['available'] is True
        row120 = _ma(block, 120)
        assert row120['available'] is False
        assert row120['ma'] is None
        # 60 个交易日时 60 日窗恰好够；120 才不够
        assert '60' in row120['reason']


class TestMomentum:
    def test_momentum_uses_natural_month_windows(self):
        block = build_trend_position(_series(400))
        assert set(block['momentum']) == {'m3', 'm6', 'y1'}
        assert block['momentum']['m3'] is not None
        assert block['momentum']['y1'] is not None

    def test_momentum_none_when_history_too_short_for_window(self):
        block = build_trend_position(_series(120))
        assert block['momentum']['m3'] is not None
        assert block['momentum']['y1'] is None

    def test_momentum_matches_index_returns_same_windows(self):
        from app.services.index.index_metrics import compute_period_returns

        series = _series(400)
        rows = [(d.isoformat(), c) for d, c in series]
        expected = compute_period_returns(rows, windows=(('m3', 3), ('y1', 12)), volatility=False)
        block = build_trend_position(series)
        assert block['momentum']['m3'] == expected['returns']['m3']
        assert block['momentum']['y1'] == expected['returns']['y1']


class TestOrdering:
    def test_unsorted_input_is_sorted_internally(self):
        series = _series(200)
        assert build_trend_position(list(reversed(series))) == build_trend_position(series)

    def test_non_positive_close_dropped(self):
        series = _series(200)
        dirty = series + [(date(2030, 1, 1), 0.0)]
        block = build_trend_position(dirty)
        assert block['as_of'] == series[-1][0].isoformat()
