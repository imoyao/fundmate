# -*- coding: utf-8 -*-
"""多策略批次单测：长期持有 / 波段交易 / 价值投资的规则与降级口径。

全部纯计算，不连库。判据：
- 规则阈值可复算（回撤检查线 / 净值分位 / 估值分位）；
- 样本或估值数据不足诚实返回 WATCH，不拿净值或其它数据冒充；
- 文案只陈述规则状态，不含「建议」类祈使措辞。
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
)
from app.services.strategy_engine.registry import registry
from app.services.strategy_engine.strategies.long_term_hold import LongTermHoldStrategy
from app.services.strategy_engine.strategies.swing_trading import SwingTradingStrategy
from app.services.strategy_engine.strategies.value_investing import ValueInvestingStrategy

BASE_DAY = date(2026, 1, 1)


def _series(values) -> tuple[SeriesPoint, ...]:
    return tuple(SeriesPoint(date=BASE_DAY + timedelta(days=i), value=float(v)) for i, v in enumerate(values))


def _ctx(values=(), *, extra=None, **params) -> StrategyContext:
    return StrategyContext(
        symbol='000001',
        name='测试标的',
        series=_series(values),
        params=params,
        extra=extra or {},
    )


def _valuation(pct, pe=12.34, **over) -> dict:
    data = {'index_code': '000300', 'pe': pe, 'pe_percentile': pct, 'as_of': date(2026, 6, 30)}
    data.update(over)
    return {'valuation': data}


# ── 注册与元信息 ──────────────────────────────────────────────────────────


def test_new_strategies_registered_with_expected_data_dependencies():
    for code in ('long_term_hold', 'swing_trading', 'value_investing'):
        assert registry.get(code) is not None
    assert registry.require('long_term_hold').meta.required_data == frozenset({'nav'})
    assert registry.require('swing_trading').meta.required_data == frozenset({'nav'})
    value = registry.require('value_investing')
    assert value.meta.required_data == frozenset({'valuation'})
    assert value.meta.family is StrategyFamily.VALUATION
    codes = {s.meta.code for s in registry.satisfiable(['nav', 'valuation'])}
    assert {'long_term_hold', 'swing_trading', 'value_investing'} <= codes
    only_nav = {s.meta.code for s in registry.satisfiable(['nav'])}
    assert 'value_investing' not in only_nav


# ── 长期持有 ──────────────────────────────────────────────────────────────


def test_long_term_hold_within_drawdown_line():
    rising = [100.0 + i * 0.5 for i in range(250)]
    signal = LongTermHoldStrategy().evaluate(_ctx(rising))
    assert signal.action is SignalAction.HOLD
    assert signal.state is PositionState.HOLDING
    assert signal.metrics['drawdown_pct'] == 0.0
    assert '30%' in signal.reason and '未超过' in signal.reason
    assert signal.metrics['nav'] == round(rising[-1], 6)


def test_long_term_hold_drawdown_breach_reduces():
    values = [100.0 + i for i in range(249)] + [100.0]
    signal = LongTermHoldStrategy().evaluate(_ctx(values))
    peak = 348.0
    expected = round((peak - 100.0) / peak * 100.0, 2)
    assert signal.metrics['drawdown_pct'] == expected
    assert expected >= 30.0
    assert signal.action is SignalAction.REDUCE
    assert signal.state is PositionState.REDUCING
    assert '达到 30% 检查线' in signal.reason


def test_long_term_hold_insufficient_or_invalid():
    short = LongTermHoldStrategy().evaluate(_ctx([1.0] * 10))
    assert short.action is SignalAction.WATCH
    assert short.state is PositionState.WATCHING
    assert '不足' in short.reason

    for bad in ({'window': 1}, {'check_drawdown_pct': 0}, {'check_drawdown_pct': 101}):
        with pytest.raises(ValueError):
            LongTermHoldStrategy().evaluate(_ctx([1.0] * 300, **bad))


# ── 波段交易 ──────────────────────────────────────────────────────────────


def test_swing_trading_low_percentile_buys():
    falling = [120.0 - i for i in range(120)]
    signal = SwingTradingStrategy().evaluate(_ctx(falling))
    assert signal.action is SignalAction.BUY
    assert signal.state is PositionState.TRIAL
    assert signal.metrics['percentile'] <= 20.0
    assert '不高于 20% 低位线' in signal.reason


def test_swing_trading_high_percentile_reduces():
    rising = [1.0 + i for i in range(120)]
    signal = SwingTradingStrategy().evaluate(_ctx(rising))
    assert signal.action is SignalAction.REDUCE
    assert signal.state is PositionState.REDUCING
    assert signal.metrics['percentile'] >= 80.0
    assert '不低于 80% 高位线' in signal.reason


def test_swing_trading_middle_holds_and_custom_thresholds():
    values = list(range(1, 120)) + [60.5]  # 120 个点，当前值落在 49.2% 分位
    signal = SwingTradingStrategy().evaluate(_ctx(values))
    assert signal.action is SignalAction.HOLD
    assert signal.state is PositionState.HOLDING
    assert 20.0 < signal.metrics['percentile'] < 80.0
    assert '位于 20%～80% 区间内' in signal.reason

    # 自定义阈值：49.2% 已不低于 40% 高位线 ⇒ REDUCE
    custom = SwingTradingStrategy().evaluate(_ctx(values, buy_percentile=10.0, sell_percentile=40.0))
    assert custom.action is SignalAction.REDUCE


def test_swing_trading_insufficient_or_invalid():
    short = SwingTradingStrategy().evaluate(_ctx([1.0] * 10))
    assert short.action is SignalAction.WATCH
    assert short.state is PositionState.WATCHING

    for bad in (
        {'lookback': 1},
        {'buy_percentile': 80.0, 'sell_percentile': 20.0},
        {'buy_percentile': -1.0, 'sell_percentile': 80.0},
    ):
        with pytest.raises(ValueError):
            SwingTradingStrategy().evaluate(_ctx([1.0] * 200, **bad))


# ── 价值投资 ──────────────────────────────────────────────────────────────


def test_value_investing_without_valuation_or_percentile_degrades():
    strategy = ValueInvestingStrategy()
    no_data = strategy.evaluate(_ctx([1.0] * 10))
    assert no_data.action is SignalAction.WATCH
    assert '暂无对应指数估值数据' in no_data.reason

    no_pct = strategy.evaluate(_ctx([1.0] * 10, extra=_valuation(None)))
    assert no_pct.action is SignalAction.WATCH
    assert '缺少可用估值分位' in no_pct.reason

    dirty = strategy.evaluate(_ctx([1.0] * 10, extra=_valuation(True)))
    assert dirty.action is SignalAction.WATCH


def test_value_investing_thresholds_and_metrics():
    strategy = ValueInvestingStrategy()
    low = strategy.evaluate(_ctx([], extra=_valuation(25.0)))
    assert low.action is SignalAction.BUY
    assert low.state is PositionState.TRIAL
    assert low.metrics == {'pe_percentile': 25.0, 'pe': 12.34, 'index_code': '000300'}
    assert low.as_of == date(2026, 6, 30)
    assert 'PE 12.34' in low.reason and '25.0%' in low.reason and '不高于 30%' in low.reason

    mid = strategy.evaluate(_ctx([], extra=_valuation(50.0)))
    assert mid.action is SignalAction.HOLD
    assert mid.state is PositionState.HOLDING

    high = strategy.evaluate(_ctx([], extra=_valuation(70.0)))
    assert high.action is SignalAction.REDUCE
    assert high.state is PositionState.REDUCING
    assert '不低于 70%' in high.reason


def test_value_investing_custom_thresholds_invalid_and_no_pe():
    strategy = ValueInvestingStrategy()
    custom = strategy.evaluate(_ctx([], extra=_valuation(40.0), buy_percentile=35.0, sell_percentile=45.0))
    assert custom.action is SignalAction.HOLD
    no_pe = strategy.evaluate(_ctx([], extra=_valuation(20.0, pe=None)))
    assert no_pe.action is SignalAction.BUY
    assert 'pe' not in no_pe.metrics
    assert 'PE' not in no_pe.reason

    with pytest.raises(ValueError):
        strategy.evaluate(_ctx([], extra=_valuation(50.0), buy_percentile=70.0, sell_percentile=30.0))


def test_strategy_reasons_have_no_advice_wording():
    samples = [
        LongTermHoldStrategy().evaluate(_ctx([100.0 + i for i in range(250)])),
        LongTermHoldStrategy().evaluate(_ctx([100.0 + i for i in range(249)] + [100.0])),
        SwingTradingStrategy().evaluate(_ctx([120.0 - i for i in range(120)])),
        SwingTradingStrategy().evaluate(_ctx([1.0 + i for i in range(120)])),
        SwingTradingStrategy().evaluate(_ctx([1.0] * 10)),
        ValueInvestingStrategy().evaluate(_ctx([], extra=_valuation(10.0))),
        ValueInvestingStrategy().evaluate(_ctx([], extra=_valuation(90.0))),
        ValueInvestingStrategy().evaluate(_ctx([], extra=None)),
    ]
    for signal in samples:
        assert '建议' not in signal.reason
