# -*- coding: utf-8 -*-
"""行为反推测试（#2225）——纯数据输入，不连库。"""

from datetime import date, timedelta

import pytest

from app.services.strategy_engine.behavior_profile import TradeRecord, build_behavior_profile
from app.services.strategy_engine.contracts import SeriesPoint

D0 = date(2025, 1, 1)


def _series(values, start: date = D0) -> tuple[SeriesPoint, ...]:
    return tuple(SeriesPoint(date=start + timedelta(days=i), value=v) for i, v in enumerate(values))


def _trade(day_offset: int, side: str, qty: float, price: float) -> TradeRecord:
    return TradeRecord(
        symbol='000001', trade_date=D0 + timedelta(days=day_offset), side=side, quantity=qty, price=price
    )


def test_empty_trades_returns_unknown():
    profile = build_behavior_profile('000001', [], _series([1.0, 1.1]))
    assert profile.trade_count == 0
    assert profile.classified_as == 'unknown'


def test_long_hold_classification():
    """买入持有 400 天未卖 → 长期持有。"""
    trades = [_trade(0, 'buy', 1000.0, 1.0)]
    series = _series([1.0 + i * 0.001 for i in range(500)])
    profile = build_behavior_profile('000001', trades, series, today=D0 + timedelta(days=400))
    assert profile.avg_hold_days == 400
    assert profile.classified_as == 'long_hold'


def test_short_hold_classification():
    """买入 10 天后卖出 → 短线频繁交易。"""
    trades = [_trade(0, 'buy', 1000.0, 1.0), _trade(10, 'sell', 1000.0, 1.05)]
    series = _series([1.0 + i * 0.001 for i in range(60)])
    profile = build_behavior_profile('000001', trades, series)
    assert profile.avg_hold_days == 10
    assert profile.classified_as == 'frequent'


def test_early_exit_cost_positive_when_price_kept_rising():
    """卖在 1.05、后来涨到 1.20 → 提前卖出少赚 (1.20-1.05)*1000 = 150。"""
    trades = [_trade(0, 'buy', 1000.0, 1.0), _trade(30, 'sell', 1000.0, 1.05)]
    series = _series([1.0 + i * 0.004 for i in range(60)])  # 末值 ≈ 1.236
    profile = build_behavior_profile('000001', trades, series)
    assert profile.early_exit_cost is not None
    assert profile.early_exit_cost > 0


def test_early_exit_cost_can_be_negative():
    """卖在 1.20、后来跌到 1.10 → 提前卖出反而躲过了下跌，代价为负（如实呈现）。"""
    trades = [_trade(0, 'buy', 1000.0, 1.0), _trade(30, 'sell', 1000.0, 1.20)]
    series = _series([1.0] * 30 + [1.10])
    profile = build_behavior_profile('000001', trades, series)
    assert profile.early_exit_cost == pytest.approx(-100.0)


def test_profitable_sell_ratio():
    """两卖一赚一亏 → 50%。"""
    trades = [
        _trade(0, 'buy', 1000.0, 1.0),
        _trade(10, 'buy', 1000.0, 1.0),
        _trade(20, 'sell', 1000.0, 1.20),  # 盈利
        _trade(30, 'sell', 1000.0, 0.90),  # 亏损
    ]
    series = _series([1.0] * 40)
    profile = build_behavior_profile('000001', trades, series)
    assert profile.profitable_sell_ratio == pytest.approx(50.0)
    assert profile.evidence['closed_pairs'] == 2


def test_fifo_partial_fill():
    """一笔买 1000，分两次各卖 400 → 第二笔卖只能配到剩余 200 份的那部分。"""
    trades = [
        _trade(0, 'buy', 1000.0, 1.0),
        _trade(10, 'sell', 400.0, 1.10),
        _trade(20, 'sell', 400.0, 1.10),
    ]
    series = _series([1.0] * 40)
    profile = build_behavior_profile('000001', trades, series)
    assert profile.evidence['closed_pairs'] == 2
    assert profile.profitable_sell_ratio == pytest.approx(100.0)


def test_no_side_effect_on_input():
    """行为反推不得修改传入的交易列表。"""
    trades = [_trade(0, 'buy', 1000.0, 1.0)]
    snapshot = list(trades)
    build_behavior_profile('000001', trades, _series([1.0] * 10))
    assert trades == snapshot


# ── 卖出时机拆分（docs/design/strategy-behavior-metrics-redesign.md §2.1/§5）──


def test_early_exit_split_mixed_sides():
    """一躲过一少赚：两桶恒正、方向由字段名承载；带符号的 early_exit_cost 契约不变。"""
    # 序列：D0-9 净值 1.0，D10 冲到 1.5，D11（最后净值日）回落 1.2
    values = [1.0] * 10 + [1.5, 1.2]
    trades = [
        _trade(0, 'buy', 1000.0, 1.0),
        _trade(1, 'buy', 1000.0, 1.0),
        _trade(10, 'sell', 1000.0, 1.5),  # 卖在顶、卖后跌到 1.2 → 躲过 300
        _trade(11, 'sell', 1000.0, 1.1),  # 卖在 1.1、基准 1.2 → 少赚 100
    ]
    profile = build_behavior_profile('000001', trades, _series(values))
    assert profile.early_exit_cost == pytest.approx(-200.0)  # 契约字段：负=总体躲过
    assert profile.early_exit_dodge_amount == pytest.approx(300.0)
    assert profile.early_exit_dodge_count == 1
    assert profile.early_exit_gain_amount == pytest.approx(100.0)
    assert profile.early_exit_gain_count == 1
    payload = profile.to_dict()
    assert payload['early_exit_dodge_amount'] == pytest.approx(300.0)
    assert payload['early_exit_gain_count'] == 1


def test_early_exit_split_zero_delta_counted_nowhere():
    """卖价恰等于基准净值（delta == 0）：不计入任何一侧，也不计入任何一笔。"""
    trades = [
        _trade(0, 'buy', 500.0, 1.0),
        _trade(5, 'sell', 500.0, 1.2),  # 与最后净值 1.2 相等
    ]
    series = _series([1.0] * 5 + [1.2])
    profile = build_behavior_profile('000001', trades, series)
    assert profile.early_exit_cost == pytest.approx(0.0)
    assert profile.early_exit_dodge_count == 0
    assert profile.early_exit_gain_count == 0
    assert profile.early_exit_dodge_amount == pytest.approx(0.0)
    assert profile.early_exit_gain_amount == pytest.approx(0.0)
    assert profile.evidence['closed_pairs'] == 1  # 配对成立，只是 delta 为零


def test_early_exit_split_none_without_closed_pairs():
    """只有买入没有卖出：拆分四字段诚实降级为 None，early_exit_cost 维持旧口径 0.0。"""
    trades = [_trade(0, 'buy', 1000.0, 1.0)]
    profile = build_behavior_profile('000001', trades, _series([1.0] * 10))
    assert profile.early_exit_cost == pytest.approx(0.0)
    assert profile.early_exit_dodge_amount is None
    assert profile.early_exit_dodge_count is None
    assert profile.early_exit_gain_amount is None
    assert profile.early_exit_gain_count is None


def test_early_exit_split_summary_equivalence():
    """跨标的聚合：净效果（gain − dodge）与带符号 total_early_exit_cost 恒等；window_end 取最大基准日。"""
    from app.services.strategy_engine.behavior_profile import early_exit_split_summary

    # 标的 A：躲过 300 + 少赚 100（同 test_early_exit_split_mixed_sides）
    prof_a = build_behavior_profile(
        '000001',
        [
            _trade(0, 'buy', 1000.0, 1.0),
            _trade(1, 'buy', 1000.0, 1.0),
            _trade(10, 'sell', 1000.0, 1.5),
            _trade(11, 'sell', 1000.0, 1.1),
        ],
        _series([1.0] * 10 + [1.5, 1.2]),
    ).to_dict()
    # 标的 B：只少赚（卖在 1.0、基准涨到 1.2）；序列多给两天，window_end 应取 B 的
    prof_b = build_behavior_profile(
        '000002',
        [_trade(0, 'buy', 1000.0, 1.0), _trade(5, 'sell', 1000.0, 1.0)],
        _series([1.0] * 5 + [1.1, 1.2, 1.2]),
    ).to_dict()
    prof_b['symbol'] = '000002'
    prof_b['evidence'] = {**prof_b['evidence'], 'last_nav_date': '2025-01-20'}

    split = early_exit_split_summary([prof_a, prof_b])
    assert split is not None
    assert split['dodge_amount'] == pytest.approx(300.0)
    assert split['dodge_count'] == 1
    assert split['gain_amount'] == pytest.approx(300.0)  # 100 + 200（B：1.2-1.0=0.2×1000）
    assert split['gain_count'] == 2
    assert split['window_end'] == '2025-01-20'  # 两侧取最大：A 是 01-12，B 伪造成 01-20
    total = prof_a['early_exit_cost'] + prof_b['early_exit_cost']
    assert split['gain_amount'] - split['dodge_amount'] == pytest.approx(total)


def test_early_exit_split_summary_none_when_no_pairs():
    """全部标的都没有配对卖出 → None，不伪造 0。"""
    from app.services.strategy_engine.behavior_profile import early_exit_split_summary

    prof = build_behavior_profile('000001', [_trade(0, 'buy', 1000.0, 1.0)], _series([1.0] * 10)).to_dict()
    assert early_exit_split_summary([prof]) is None
    assert early_exit_split_summary([]) is None
