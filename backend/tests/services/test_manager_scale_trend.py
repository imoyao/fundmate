# -*- coding: utf-8 -*-
"""规模稀释 × 资金流双轴序列（S5）。

钉住两处最容易静默错的地方：
1. 滚动 α 必须与 `factor_regression` 同口径、同窗口——前端另算一条「超额曲线」会和
   「因子暴露」块里的 α 徽标对不上；
2. 净流入占比的分母是**上期末份额**，不是当前份额（与 `redeem_stat` 同期初口径一致）。
"""

from datetime import date, timedelta

import numpy as np
import pytest

from app.services.manager.manager_attribution import factor_regression
from app.services.manager.manager_scale_trend import (
    MIN_ROLLING_DAYS,
    ROLLING_ALPHA_DAYS,
    rolling_alpha_series,
)

_DAYS = MIN_ROLLING_DAYS + 40


def _series():
    """构造可复现的三因子腿与基金收益（α 恒为固定值，便于逐点核对）。"""
    rng = np.random.default_rng(7)
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(_DAYS)]
    market = rng.normal(0, 0.01, _DAYS)
    size = rng.normal(0, 0.008, _DAYS)
    style = rng.normal(0, 0.006, _DAYS)
    alpha_daily = 0.0004
    fund = 0.9 * market + 0.4 * size + 0.2 * style + alpha_daily
    fr = {d: float(v) for d, v in zip(dates, fund)}
    legs = {
        'market': {d: float(v) for d, v in zip(dates, market)},
        'size': {d: float(v) for d, v in zip(dates, size)},
        'style': {d: float(v) for d, v in zip(dates, style)},
    }
    return dates, fr, legs


class TestRollingAlphaSeries:
    def test_uses_same_regression_as_attribution(self):
        """取截至报告期最近 252 个交易日做三因子回归，与归因块同源。"""
        dates, fr, legs = _series()
        report = dates[-1]
        out = rolling_alpha_series(fr, legs, [report])
        window = dates[-ROLLING_ALPHA_DAYS:]
        expected = factor_regression(
            {d: fr[d] for d in window},
            {k: {d: legs[k][d] for d in window} for k in legs},
        )
        assert out[report] == pytest.approx(expected.alpha_annual * 100.0, abs=0.01)

    def test_short_window_is_omitted_not_filled(self):
        """样本不足 min_days 时不出点——不拿几十天去硬凑「规模小时 α 高」。"""
        dates, fr, legs = _series()
        early = dates[MIN_ROLLING_DAYS - 10]
        assert early not in rolling_alpha_series(fr, legs, [early])

    def test_missing_leg_returns_empty(self):
        _, fr, legs = _series()
        del legs['style']
        assert rolling_alpha_series(fr, legs, [date(2025, 1, 1)]) == {}

    def test_report_before_nav_window_is_omitted(self):
        dates, fr, legs = _series()
        assert rolling_alpha_series(fr, legs, [dates[0] - timedelta(days=1)]) == {}


def test_missing_scale_history_reason_is_user_facing(db):
    """规模历史缺失的 reason 直接渲染在报告页/改判条件上：不得暴露回填脚本等内部指令。"""
    from app.services.manager.manager_scale import SCALE_HISTORY_MISSING_REASON
    from app.services.manager.manager_scale_capacity import build_scale_capacity
    from app.services.manager.manager_scale_trend import build_scale_trend

    trend = build_scale_trend(db, '999999', {}, {})
    assert trend['available'] is False
    assert trend['reason'] == SCALE_HISTORY_MISSING_REASON
    assert 'scripts/' not in trend['reason'] and '先跑' not in trend['reason']

    capacity = build_scale_capacity(db, '999999')
    assert capacity['reason'] == SCALE_HISTORY_MISSING_REASON
    assert 'scripts/' not in capacity['reason'] and '先跑' not in capacity['reason']
