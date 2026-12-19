# -*- coding: utf-8 -*-
"""趋势跟踪策略 + 契约/注册表的基础测试（#2224）。

全部为纯计算用例，不连数据库——策略层本就不该依赖 DB。
"""

from datetime import date, timedelta

import pytest

from app.services.strategy_engine import strategies  # noqa: F401  触发注册
from app.services.strategy_engine.contracts import (
    PositionState,
    SeriesPoint,
    SignalAction,
    StrategyContext,
    StrategyFamily,
    simple_moving_average,
)
from app.services.strategy_engine.registry import registry
from app.services.strategy_engine.strategies.trend import TrendFollowingStrategy

BASE_DAY = date(2026, 1, 1)


def _series(values, start: date = BASE_DAY) -> tuple[SeriesPoint, ...]:
    return tuple(SeriesPoint(date=start + timedelta(days=i), value=v) for i, v in enumerate(values))


def _ctx(values, **params) -> StrategyContext:
    return StrategyContext(symbol='000001', name='测试标的', series=_series(values), params=params)


def test_sma_prefix_is_none_not_zero():
    """长度不足返回 None——不能补 0，否则信号会假装自己有效。"""
    ma = simple_moving_average([1.0, 2.0, 3.0], window=5)
    assert ma == [None, None, None]


def test_sma_value():
    assert simple_moving_average([1.0, 2.0, 3.0], window=2)[-1] == pytest.approx(2.5)


def test_registry_registers_trend():
    assert registry.get('trend_following') is not None
    assert 'trend_following' in registry.codes()
    assert registry.by_family(StrategyFamily.TIMING)


def test_registry_satisfiable_filters_by_data():
    """数据不足（无 nav）时趋势策略不该出现在可运行列表里。"""
    assert registry.satisfiable(['nav'])
    assert not registry.satisfiable([])


def test_insufficient_history_returns_watch():
    """样本不足 → WATCH + WATCHING，而不是硬算出个方向。"""
    signal = TrendFollowingStrategy().evaluate(_ctx([1.0] * 10))
    assert signal.action is SignalAction.WATCH
    assert signal.state is PositionState.WATCHING
    assert '不足' in signal.reason


def test_uptrend_signals_buy():
    rising = [100.0 + i * 0.5 for i in range(80)]
    signal = TrendFollowingStrategy().evaluate(_ctx(rising))
    assert signal.action is SignalAction.BUY
    assert signal.state is PositionState.HOLDING
    assert signal.metrics['nav'] > signal.metrics['ma20'] > signal.metrics['ma60']


def test_downtrend_signals_sell():
    falling = [200.0 - i * 0.6 for i in range(80)]
    signal = TrendFollowingStrategy().evaluate(_ctx(falling))
    assert signal.action is SignalAction.SELL
    assert signal.state is PositionState.CLEARED


def _drop_after_plateau(low_days: int = 3, **params) -> StrategyContext:
    """长期横盘后急跌：最后 low_days 个交易日收在 60 日线下方，之前都在线上。"""
    return _ctx([200.0] * 77 + [100.0] * low_days, **params)


def test_below_slow_waits_for_confirmation():
    """默认 5 日确认：跌破慢线 3 日只报走弱，不提前宣布趋势结束。"""
    signal = TrendFollowingStrategy().evaluate(_drop_after_plateau())
    assert signal.action is SignalAction.REDUCE
    assert signal.state is PositionState.REDUCING
    assert signal.metrics['below_slow_days'] == 3
    assert signal.metrics['sell_confirm_days'] == 5
    assert '未满 5 日确认阈值' in signal.reason


def test_below_slow_sells_once_confirm_met():
    """连续天数达到阈值才转 SELL；阈值可按参数覆盖。"""
    signal = TrendFollowingStrategy().evaluate(
        _drop_after_plateau(3, sell_confirm_days=3)
    )
    assert signal.action is SignalAction.SELL
    assert signal.state is PositionState.CLEARED
    assert signal.metrics['below_slow_days'] == 3
    assert '连续 3 日跌破慢线' in signal.reason


def test_confirm_one_restores_single_day_rule():
    """sell_confirm_days=1 保留老口径：单日跌破即结束。"""
    signal = TrendFollowingStrategy().evaluate(
        _drop_after_plateau(1, sell_confirm_days=1)
    )
    assert signal.action is SignalAction.SELL
    assert signal.metrics['below_slow_days'] == 1


def test_meta_summary_carries_backtest_warning():
    """策略说明写清 5 日确认来自回测，而不是随手加的延迟。"""
    assert '连续 5 日' in TrendFollowingStrategy.meta.summary
    assert '回测' in TrendFollowingStrategy.meta.summary


def test_watch_has_no_action_word_in_reason():
    """合规：任何信号的文案都不得出现「建议」字样。"""
    cases = (
        [1.0] * 10,
        [100.0 + i for i in range(80)],
        [200.0 - i for i in range(80)],
        [200.0] * 77 + [100.0] * 3,
    )
    for values in cases:
        signal = TrendFollowingStrategy().evaluate(_ctx(values))
        assert '建议' not in signal.reason


def test_invalid_windows_raise():
    with pytest.raises(ValueError):
        TrendFollowingStrategy().evaluate(_ctx([1.0] * 80, fast_window=60, slow_window=20))


def test_invalid_confirm_days_raise():
    with pytest.raises(ValueError):
        TrendFollowingStrategy().evaluate(
            _drop_after_plateau(3, sell_confirm_days=0)
        )
