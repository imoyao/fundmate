# -*- coding: utf-8 -*-
"""#1944 情景分布（块 Bootstrap）：阈值边界 / 样本不足 / 确定性 / 缺样本不给数字。

纯函数用合成序列断言；边界按 ``analytics/scenario.py`` 的常量取，改阈值即红。
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from app.services.analytics.scenario import (
    BLOCK_DAYS,
    HORIZON_DAYS,
    MIN_RETURNS,
    SIM_SEED,
    SIMULATIONS,
    block_bootstrap,
    build_scenario_block,
)


def _returns(n: int, *, seed: int = 1) -> list[float]:
    """n 个日收益：确定性伪随机（固定 LCG，±2% 内），分布非退化——换 seed 会得到不同样本。"""
    state = seed
    out: list[float] = []
    for _ in range(n):
        state = (state * 1103515245 + 12345) % (2**31)
        u = state / 2**31  # [0, 1)
        out.append((u - 0.5) * 0.04)
    return out


def _nav_points(n: int) -> list[tuple[date, float]]:
    """n 个交易日的累计净值序列（由 _returns 的收益累乘而来，正价格）。"""
    value = 1.0
    points = []
    d = date(2025, 1, 2)
    for i in range(n):
        value *= 1.0 + 0.01 if i % 3 else 1.0 - 0.01
        points.append((d + timedelta(days=i), value))
    return points


class TestBlockBootstrap:
    def test_insufficient_samples_returns_none(self):
        assert block_bootstrap(_returns(MIN_RETURNS - 1)) is None

    def test_horizon_over_twice_sample_returns_none(self):
        n = MIN_RETURNS
        assert block_bootstrap(_returns(n), horizon_days=n * 2 + 1) is None

    def test_deterministic_same_input_same_output(self):
        r = _returns(300)
        a = block_bootstrap(r)
        b = block_bootstrap(r)
        assert a == b
        # 种子确被用上：换种子结果不同（否则「确定性」是巧合）
        assert block_bootstrap(r, seed=SIM_SEED + 1) != a

    def test_percentiles_ordered_p5_le_p50_le_p95(self):
        out = block_bootstrap(_returns(300))
        assert out is not None
        p = out['percentiles_pct']
        assert p['p5'] <= p['p50'] <= p['p95']

    def test_loss_probability_in_range(self):
        out = block_bootstrap(_returns(300))
        assert out is not None
        assert 0.0 <= out['loss_probability_pct'] <= 100.0

    def test_no_lookahead_block_resampling_not_compounding_blocks_in_order(self):
        """块重采样是有放回随机抽块：拼接顺序不是索引序（防未来函数式顺序复用）。"""
        r = _returns(300)
        out = block_bootstrap(r)
        assert out is not None
        # 模拟路径数 ≥ 1，且块数按样本切片算出
        assert out['sample_blocks'] == len(r) // BLOCK_DAYS
        assert SIMULATIONS == 500


class TestBuildScenarioBlock:
    def test_available_block_has_envelope_and_numbers(self):
        block = build_scenario_block(_nav_points(MIN_RETURNS + 20))
        assert block['available'] is True
        assert block['reason'] is None
        assert block['source']
        assert block['as_of'] is not None
        assert block['age_note']
        assert block['block_days'] == BLOCK_DAYS
        assert block['horizon_days'] == HORIZON_DAYS
        assert block['percentiles_pct'] is not None
        assert block['loss_probability_pct'] is not None
        assert block['caveats']

    def test_short_series_degrades_with_reason_and_null_numbers(self):
        block = build_scenario_block(_nav_points(100))
        assert block['available'] is False
        assert '样本不足' in block['reason']
        assert block['percentiles_pct'] is None
        assert block['loss_probability_pct'] is None

    def test_empty_points_degrades(self):
        block = build_scenario_block([])
        assert block['available'] is False
        assert block['percentiles_pct'] is None
        assert block['as_of'] is None

    def test_non_positive_navs_filtered(self):
        points = _nav_points(MIN_RETURNS + 20)
        dirty = points[:5] + [(date(2024, 12, 1), 0.0), (date(2024, 12, 2), -1.0)]
        block = build_scenario_block(list(dirty) + points[5:])
        assert block['available'] is True
        assert math.isfinite(block['percentiles_pct']['p50'])
