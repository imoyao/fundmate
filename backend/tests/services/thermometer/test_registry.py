# -*- coding: utf-8 -*-
"""温度计目录：分位、五档、卡片拼装、综合温度不落历史的口径。"""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from app.services.thermometer import registry


def _series(values, start=date(2026, 1, 1)):
    return [(start + timedelta(days=i), float(v)) for i, v in enumerate(values)]


def test_percentile_needs_enough_history():
    """不足 20 天不给分位：宁可显示「—」也不给假精度。"""
    short = _series(range(10))
    assert registry.percentile_of([v for _, v in short], 5) is None
    long_series = _series(range(30))
    assert registry.percentile_of([v for _, v in long_series], 30) == 100.0
    assert registry.percentile_of([v for _, v in long_series], 0) == 0.0


def test_percentile_excludes_equal_values():
    """严格小于：当前值是历史最高时不该恒为 100（等值不算「更低」）。"""
    values = [10.0] * 20
    assert registry.percentile_of(values, 10.0) == 0.0


def test_zone_label_matches_five_bands():
    assert registry.zone_label(90) == '超高温'
    assert registry.zone_label(50) == '中温'
    assert registry.zone_label(5) == '超低温'
    assert registry.zone_label(None) == ''


def test_build_card_delta_uses_thirty_day_base():
    spec = registry.SPECS_BY_KEY['dividend']
    series = _series([40] * 30 + [50])
    card = registry.build_card(spec, value=50, as_of=series[-1][0], series=series)
    # 30 个交易日前的那一条是 40（len=31 → 取 [-31]）
    assert card['delta_30d'] == 10.0
    assert card['history_days'] == 31
    assert card['zone'] == '中温'
    assert card['bound'] == {'count': 0, 'names': []}


def test_specs_declare_capabilities():
    """#3571：每个指标必须声明三项能力，取值合法（准入规则①）。"""
    schemes = {registry.ZONE_GENERIC, registry.ZONE_CUSTOM, registry.ZONE_NONE}
    for spec in registry.SPECS:
        assert isinstance(spec.has_history, bool), spec.key
        assert isinstance(spec.bindable, bool), spec.key
        assert spec.zone_scheme in schemes, spec.key
    # 语义未实证的军工 PH 值不贴档；#3568 起 composite 有回算历史（#3590）
    assert registry.SPECS_BY_KEY['military'].zone_scheme == registry.ZONE_NONE
    assert registry.SPECS_BY_KEY['composite'].has_history is True


def test_build_card_exposes_capabilities():
    """#3571：能力字段必须透出到 card，UI 才能按声明降级。"""
    spec = registry.SPECS_BY_KEY['military']
    card = registry.build_card(spec, value=42, as_of=date(2026, 12, 10), series=_series([40, 42]))
    assert card['has_history'] is True
    assert card['zone_scheme'] == 'none'
    assert card['bindable'] is True
    composite = registry.build_card(registry.SPECS_BY_KEY['composite'], value=55, as_of=None, series=[])
    assert composite['has_history'] is True
    assert composite['trend'] == []
    assert 'no_history' not in composite['extra']


def test_history_capability_is_single_source():
    """#3590：声明 / 空态理由 / 趋势序列出自同一函数，反向改声明即整体翻转。"""
    spec = registry.SPECS_BY_KEY['composite']
    series = _series([50, 60, 70])
    cap = registry.history_capability(spec, series)
    assert cap['has_history'] is True
    assert cap['no_history'] is False
    assert cap['trend'] == [50.0, 60.0, 70.0]
    assert cap['history_days'] == 3

    off = replace(spec, has_history=False)
    off_cap = registry.history_capability(off, series)
    assert off_cap['has_history'] is False
    assert off_cap['no_history'] is True
    card = registry.build_card(off, value=70, as_of=date(2026, 1, 3), series=series)
    assert card['has_history'] is False
    assert card['extra']['no_history'] is True


def test_load_all_series_includes_composite_via_recompute(monkeypatch):
    """#3590：composite 序列由 #3568 的回算统一补齐，调用方无需特判来源。"""
    monkeypatch.setattr(registry, 'load_series', lambda db, spec: [])
    monkeypatch.setattr(
        registry,
        'build_composite_history',
        lambda days, db=None: {
            'dates': ['2026-12-10', '2026-12-11'],
            'values': [55.0, 56.0],
            'levels': ['中温', '中温'],
        },
    )
    out = registry.load_all_series(object())
    assert out['composite'] == [(date(2026, 12, 10), 55.0), (date(2026, 12, 11), 56.0)]
    assert all(not out[s.key] for s in registry.SPECS if s.key != 'composite')


def test_build_card_without_value_is_explicit_not_zero():
    spec = registry.SPECS_BY_KEY['dividend']
    card = registry.build_card(spec, value=None, as_of=None, series=[])
    assert card['value'] is None
    assert card['level'] == '暂无数据'
    assert card['percentile'] is None


def test_resolve_cards_reads_composite_from_overview_and_others_from_series():
    overview = {
        'updated_at': '2026-12-10 20:00:00',
        'composites': {
            'composite_temperature': {'value': 61.5, 'level': '偏高'},
            'southern_bonus_detail': {
                'trade_date': '2026-12-10',
                'zone_note': '红利资产拥挤',
                'breakdown': {'valuation': 93, 'crowding': 91, 'sentiment': 86},
                'backtest': [{'period': '1年', 'avg_return': '12.3', 'win_rate': '78'}],
            },
        },
    }
    series = {
        'composite': _series([58, 59, 60, 61]),
        'dividend': _series([50] * 20 + [90]),
        'military': _series([25] * 20),
    }
    cards = registry.resolve_cards(overview, series, {'dividend': {'count': 2, 'names': ['红利A', '红利B']}})
    by_key = {c['key']: c for c in cards}

    assert by_key['composite']['value'] == 61.5
    assert by_key['composite']['has_history'] is True
    assert 'no_history' not in by_key['composite']['extra']
    assert by_key['composite']['trend'] == [58.0, 59.0, 60.0, 61.0]
    assert by_key['composite']['history_days'] == 4
    assert by_key['dividend']['value'] == 90.0
    assert by_key['dividend']['zone'] == '超高温'
    assert by_key['dividend']['bound']['count'] == 2
    assert by_key['dividend']['extra']['breakdown']['valuation'] == 93
    assert by_key['dividend']['extra']['backtest'][0]['win_rate'] == '78'
    assert by_key['dividend']['extra']['zone_distribution']['中温'] == 20
    assert by_key['military']['extra']['partial_history'] is True
    assert by_key['wide']['value'] is None


def test_registry_has_no_duplicate_keys_and_all_bindable_keys_exist():
    keys = [spec.key for spec in registry.SPECS]
    assert len(keys) == len(set(keys))
    assert registry.FALLBACK_KEY in keys
    for spec in registry.SPECS:
        if spec.bindable:
            assert spec.topic_keywords or spec.key == registry.FALLBACK_KEY


def test_zone_distribution_sums_to_series_length():
    series = _series([10, 30, 50, 70, 90, 95])
    dist = registry.zone_distribution(series)
    assert sum(dist.values()) == len(series)
    assert dist['超高温'] == 2


@pytest.mark.parametrize('key', ['composite', 'dividend', 'military'])
def test_key_specs_present(key):
    assert key in registry.SPECS_BY_KEY
