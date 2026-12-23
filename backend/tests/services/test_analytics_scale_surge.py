# -*- coding: utf-8 -*-
"""#1941 A1（RF2 规模暴增）：份额口径 + 绝对规模地板 + 不足期不猜「没暴增」。

断言点：阈值边界（+100% / 2 亿元两个条件同时成立才触发）、份数不足 5 期如实降级、
份额缺失 / 非正不补 0、净资产口径不单独触发（净值涨不是「涌入的钱」）、
`scale_surge_flag` 未触发返回 None（不要产出一条「没暴增」的旗）。
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.services.analytics.scale_surge import (
    SCALE_SURGE_LOOKBACK_QUARTERS,
    SCALE_SURGE_MIN_NET_ASSETS_YI,
    SCALE_SURGE_PCT,
    build_scale_surge,
    scale_surge_flag,
)

_PERIODS = (
    date(2025, 12, 31),
    date(2025, 9, 30),
    date(2025, 6, 30),
    date(2025, 3, 31),
    date(2024, 12, 31),
)


def _points(*rows):
    """按报告期**降序**造 ScalePoint 序列（与 manager_scale.load_scale_history 同序）。"""
    return [
        SimpleNamespace(report_date=_PERIODS[i], total_shares=shares, net_assets=assets)
        for i, (shares, assets) in enumerate(rows)
    ]


def test_five_points_required_and_reason_when_short():
    short = build_scale_surge(_points((10.0, 20.0), (9.0, 19.0), (8.0, 18.0), (7.0, 17.0)))
    assert short['available'] is False
    assert '不足' in short['reason']
    assert short['triggered'] is False
    assert short['share_growth_pct'] is None


def test_threshold_boundary_both_conditions():
    # 4 期前 10 亿份 → 期末 20 亿份 = 恰好 +100%；净资产 20 亿元 ≥ 2 亿元 ⇒ 触发
    hit = build_scale_surge(_points((20.0, 40.0), (19.0, 38.0), (18.0, 36.0), (17.0, 34.0), (10.0, 20.0)))
    assert hit['available'] is True
    assert hit['share_growth_pct'] == SCALE_SURGE_PCT
    assert hit['triggered'] is True

    # 差一点点（+99.9%）不触发
    below = build_scale_surge(_points((19.99, 40.0), (19.0, 38.0), (18.0, 36.0), (17.0, 34.0), (10.0, 20.0)))
    assert below['share_growth_pct'] < SCALE_SURGE_PCT
    assert below['triggered'] is False


def test_small_net_assets_below_floor_does_not_trigger():
    """份额翻倍但期末净资产 1.99 亿元（< 2 亿地板）⇒ 不触发，避免把迷你基金的小基数放大当暴增。"""
    tiny = build_scale_surge(_points((20.0, 1.99), (19.0, 1.8), (18.0, 1.7), (17.0, 1.6), (10.0, 1.0)))
    assert tiny['share_growth_pct'] == 100.0
    assert tiny['triggered'] is False
    assert tiny['min_net_assets_yi'] == SCALE_SURGE_MIN_NET_ASSETS_YI

    just_enough = build_scale_surge(_points((20.0, 2.0), (19.0, 1.8), (18.0, 1.7), (17.0, 1.6), (10.0, 1.0)))
    assert just_enough['triggered'] is True


def test_net_asset_growth_alone_never_triggers():
    """净资产翻倍而份额没涨（净值涨了）不触发——「规模暴增」说的是申赎带来的规模变化。"""
    nav_only = build_scale_surge(_points((10.0, 40.0), (10.0, 30.0), (10.0, 25.0), (10.0, 22.0), (10.0, 20.0)))
    assert nav_only['available'] is True
    assert nav_only['net_asset_growth_pct'] == 100.0
    assert nav_only['share_growth_pct'] == 0.0
    assert nav_only['triggered'] is False


def test_missing_or_nonpositive_base_shares_degrades():
    missing = build_scale_surge(_points((20.0, 40.0), (19.0, 38.0), (18.0, 36.0), (17.0, 34.0), (None, 20.0)))
    assert missing['available'] is False
    assert missing['reason']
    assert missing['triggered'] is False

    zero = build_scale_surge(_points((20.0, 40.0), (19.0, 38.0), (18.0, 36.0), (17.0, 34.0), (0.0, 20.0)))
    assert zero['available'] is False


def test_lookback_is_four_quarters_and_matches_source():
    """回看 4 期（最新 vs 4 期前），与 fund-xray `scale_surge_pct_4q` 同。"""
    assert SCALE_SURGE_LOOKBACK_QUARTERS == 4
    block = build_scale_surge(_points((30.0, 60.0), (28.0, 56.0), (25.0, 50.0), (20.0, 40.0), (10.0, 20.0)))
    assert block['lookback_quarters'] == 4
    assert block['base_shares_yi'] == 10.0
    assert block['latest_shares_yi'] == 30.0
    assert block['share_growth_pct'] == 200.0


def test_flag_shape_and_none_when_not_triggered():
    hit = build_scale_surge(_points((20.0, 40.0), (19.0, 38.0), (18.0, 36.0), (17.0, 34.0), (10.0, 20.0)))
    flag = scale_surge_flag(hit)
    assert flag['id'] == 'RF2'
    assert flag['level'] == 'mid'
    assert '规模暴增' in flag['title']
    assert '100%' in flag['detail']
    assert flag['evidence']['share_growth_pct'] == 100.0
    assert scale_surge_flag({'triggered': False}) is None
    assert scale_surge_flag(None) is None
