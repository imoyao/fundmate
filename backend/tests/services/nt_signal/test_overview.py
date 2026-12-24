# -*- coding: utf-8 -*-
"""探市概览锚点卡摘要纯函数单测（2026-12-15 概览 L0 改版）。

三种形态（docs/design/explore-overview-l0-v2.md §五 验收判据）：
- 异动态：最新交易日 |z| 最大的核心类别 + 方向 + z + 档位；
- 无异动态：|z|<3 也照常取 top_mover（展示不判级），max_level=None；
- 空态：dashboard 结构不完整（无 dates）→ None，端点转 data=null。
"""

import pytest

from app.services.nt_signal import overview


def _dashboard(z_by_cat, day='2026-12-12', watch=None):
    cats = [{'id': cid, 'name': cid, 'is_watch': False} for cid in z_by_cat]
    for cid in watch or []:
        cats.append({'id': cid, 'name': cid, 'is_watch': True})
    series = {cid: {'z': [z]} for cid, z in z_by_cat.items()}
    for cid in watch or []:
        series[cid] = {'z': [99.0]}  # 观察层类别即便 z 极大也不参与概览口径
    return {
        'dates': [day],
        'latest_day': day,
        'categories': cats,
        'series': series,
        'composite': [50.0],
    }


def test_summarize_anomaly_buy():
    """|z| 最大的类别是护盘方：z=+3.2 → P2，方向 buy。"""
    dash = _dashboard({'hs300': 1.0, 'csi500': 3.2})
    out = overview.summarize(dash)
    assert out['signal_date'] == '2026-12-12'
    assert out['top_mover'] == {
        'category': 'csi500',
        'name': 'csi500',
        'direction': 'buy',
        'z': 3.2,
    }
    assert out['max_level'] == 'P2'


def test_summarize_extreme_sell():
    """z=-6.5 → P1 极端，方向 sell（减持）。"""
    dash = _dashboard({'hs300': -6.5, 'csi500': 2.0})
    out = overview.summarize(dash)
    assert out['top_mover']['direction'] == 'sell'
    assert out['top_mover']['z'] == -6.5
    assert out['max_level'] == 'P1'


def test_summarize_below_threshold_keeps_mover_without_level():
    """|z|<3：照常展示数值（概览口径不限阈值），但不判级。"""
    dash = _dashboard({'hs300': 2.5})
    out = overview.summarize(dash)
    assert out['top_mover']['z'] == 2.5
    assert out['max_level'] is None


def test_summarize_excludes_watch_categories():
    """观察层类别（is_watch=True）不参与概览口径，即便它的 |z| 最大。"""
    dash = _dashboard({'hs300': 1.0}, watch=['zz500etf'])
    out = overview.summarize(dash)
    assert out['top_mover']['category'] == 'hs300'


def test_summarize_none_z_values():
    """全类别 z 缺失 → top_mover 为 None，空态。"""
    dash = _dashboard({})
    out = overview.summarize(dash)
    assert out['top_mover'] is None
    assert out['max_level'] is None


def test_summarize_invalid_dashboard():
    """无 dates（缓存缺失/结构损坏）→ None，由端点转 data=null。"""
    assert overview.summarize({}) is None
    assert overview.summarize({'dates': []}) is None


def test_z_rounded_to_one_decimal():
    """z 保留一位小数（前端展示契约），方向按原始符号判定。"""
    dash = _dashboard({'hs300': 3.46})
    out = overview.summarize(dash)
    assert out['top_mover']['z'] == 3.5

    dash2 = _dashboard({'hs300': -3.44})
    out2 = overview.summarize(dash2)
    assert out2['top_mover']['direction'] == 'sell'


@pytest.mark.parametrize('z,level', [(6.0, 'P1'), (3.0, 'P2'), (2.9, None)])
def test_level_thresholds_aligned_with_derive(z, level):
    """档位阈值与 derive 常量严格对齐（≥6 P1 / ≥3 P2 / 以下无级）。"""
    out = overview.summarize(_dashboard({'hs300': z}))
    assert out['max_level'] == level
