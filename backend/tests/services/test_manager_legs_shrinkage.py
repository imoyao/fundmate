# -*- coding: utf-8 -*-
"""可选因子腿 + α 收缩区间（#4042）判据。

三件事必须钉住：

1. **默认口径的数值一个字都不能变**：注册表的 `default` 指向的指数必须与
   `manager_deep_analysis` 里的 `BENCH_MARKET / LEG_SMALL / LEG_GROWTH / LEG_VALUE` 完全一致，
   否则「加了可选项」会顺手改掉所有人已经看过的结论；
2. **腿进指纹**：两个口径哪怕指数截止日撞在同一天，也必须算出不同指纹（否则缓存串口径）；
3. **收缩只做敏感性、不进结论**：`shrink_alpha` 单独可测，且结论层的 `satisfied` 不受它影响。
"""

from __future__ import annotations

from datetime import date

import pytest

from app.services.manager import manager_legs
from app.services.manager.manager_attribution import (
    ALPHA_PRIOR_SD_ANNUAL,
    shrink_alpha,
)
from app.services.manager.manager_conclusion import build_conclusion
from app.services.manager.manager_deep_analysis import (
    BENCH_MARKET,
    LEG_GROWTH,
    LEG_SMALL,
    LEG_VALUE,
    AnalysisInputs,
    build_fingerprint,
)

# ── 1. 注册表 ──


def test_default_preset_matches_legacy_constants():
    """默认口径 = 原有四个常量。改这里等于改所有人的历史结论，必须显式。"""
    preset = manager_legs.resolve(None)
    assert preset.key == 'default'
    market, small, growth, value = manager_legs.index_codes(preset)
    assert (market, small, growth, value) == (BENCH_MARKET, LEG_SMALL, LEG_GROWTH, LEG_VALUE)


def test_unknown_key_falls_back_to_default_instead_of_raising():
    """URL 参数写错不该把整页打成 500；回落要在响应的 legs.key 里如实体现。"""
    for bad in ('', None, 'nope', '  '):
        assert manager_legs.resolve(bad).key == 'default'


def test_all_presets_are_self_consistent():
    """每套腿都必须：market 固定、small/growth/value 非空、key 与字典键一致、有 note。"""
    for key, preset in manager_legs.PRESETS.items():
        market, small, growth, value = manager_legs.index_codes(preset)
        assert preset.key == key
        assert market == manager_legs.DEFAULT_MARKET
        assert small and growth and value
        assert growth != value, '风格腿两端不能是同一只指数'
        assert preset.note, '每套口径都要能说清它和默认差在哪'


def test_options_are_serialisable_and_ordered():
    opts = manager_legs.options()
    assert opts[0]['key'] == 'default'
    assert len(opts) == len(manager_legs.PRESETS)
    assert all({'key', 'label', 'note', 'style', 'size'} <= set(o) for o in opts)


def test_describe_carries_index_codes_and_caliber_version():
    payload = manager_legs.describe(manager_legs.resolve('gem_style'))
    assert payload['key'] == 'gem_style'
    assert payload['growth'] == '399006.SZ'
    assert payload['caliber_version'] == manager_legs.CALIBER_VERSION
    assert payload['note']


# ── 2. 指纹隔离 ──


def _inputs(legs: str) -> AnalysisInputs:
    return AnalysisInputs(
        mgr_code='m1',
        subject_fund_code='100001',
        window_start=date(2024, 1, 1),
        window_end=date(2026, 12, 24),
        marks={'885001.WI': '2026-12-23', '100001': '2026-12-23'},
        legs=legs,
    )


def test_fingerprint_differs_by_legs_even_with_identical_marks():
    """两个口径的指数截止日**恰好相同**时，也必须算出不同指纹——这就是 legs 进指纹的理由。

    变异探针：把 `build_fingerprint` 里的 `'legs'` 去掉 → 本用例两条指纹相等，转红。
    """
    default_fp = build_fingerprint(_inputs('default'))
    gem_fp = build_fingerprint(_inputs('gem_style'))
    assert default_fp != gem_fp


def test_same_legs_same_fingerprint():
    assert build_fingerprint(_inputs('csi500_size')) == build_fingerprint(_inputs('csi500_size'))


# ── 3. 收缩区间 ──


def test_shrink_pulls_estimate_toward_prior():
    """弱信号（t 小）会被先验拉向 0，强信号（t 大）几乎不动——这是精度加权的定义。"""
    weak = shrink_alpha(0.20, 0.5)
    strong = shrink_alpha(0.20, 30.0)
    assert weak.available and strong.available
    assert weak.posterior_mean_annual < strong.posterior_mean_annual
    # 强信号（t=30，标准误 0.67%）的后验几乎等于估计；弱信号（t=0.5）被压到 3% 以内
    assert strong.posterior_mean_annual == pytest.approx(0.20, abs=0.01)
    assert abs(weak.posterior_mean_annual) < 0.03
    # 中间档（t=10）仍会被先验拉走十几个点：先验 5% 与标准误 2% 是同一量级
    mid = shrink_alpha(0.20, 10.0)
    assert 0.15 < mid.posterior_mean_annual < 0.20


def test_interval_width_shrinks_with_signal():
    """t 越大 → 标准误越小 → 区间越窄。区间宽度本身就是「这个 α 有多可信」的可视化。"""
    weak = shrink_alpha(0.20, 1.0)
    strong = shrink_alpha(0.20, 5.0)
    assert (weak.high_annual - weak.low_annual) > (strong.high_annual - strong.low_annual)


def test_weak_alpha_interval_includes_zero():
    """t≈1 的 α 后验区间跨 0 ⇒「与运气无法区分」，后端要能把这条判断给出来。"""
    result = shrink_alpha(0.03, 1.0)
    assert result.low_annual < 0 < result.high_annual


def test_shrink_reports_unavailable_without_t_or_alpha():
    assert shrink_alpha(None, 2.0).available is False
    assert shrink_alpha(0.05, None).available is False
    assert shrink_alpha(0.05, 0).available is False
    assert shrink_alpha(0.05, 0).reason


def test_prior_defaults_are_pinned():
    """先验是人为设定，必须显式钉住（改了它所有区间都会变，而没人会注意到）。"""
    assert ALPHA_PRIOR_SD_ANNUAL == 0.05
    result = shrink_alpha(0.10, 2.0)
    assert result.prior_mean_annual == 0.0
    assert result.prior_sd_annual == 0.05


def test_shrinkage_does_not_touch_conclusion():
    """收缩区间**不进结论判据**：同一份 payload 加不加收缩，`satisfied` 必须完全相同。

    变异探针：在 `manager_conclusion` 里读 `attribution.shrinkage` → 本用例可能转红。
    """
    payload = {
        'attribution': {'available': True, 'alpha_annual': 10.5, 'alpha_t': 2.4, 'significant': True},
        'quadrants': {'available': True, 'cells': [{'win_rate': 62.0, 'months': 20, 'mean_excess': 1.0}]},
        'scale': {'available': True, 'scale_percentile': {'available': True, 'percentile': 55.0}},
        'cap_tier': {'available': True, 'effective': 'small', 'source': 'data'},
    }
    before = build_conclusion(payload)
    payload_with = {**payload, 'attribution': {**payload['attribution'], 'shrinkage': shrink_alpha(10.5, 2.4)}}
    after = build_conclusion(payload_with)
    assert before.satisfied == after.satisfied
    assert before.tier == after.tier
