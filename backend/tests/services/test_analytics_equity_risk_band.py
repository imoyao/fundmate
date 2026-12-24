# -*- coding: utf-8 -*-
"""#1943 P1 穿透股债暴露目标区间：档位边界 / 未设偏好 / 缺仓位数据。"""

from __future__ import annotations

from app.services.analytics.equity_risk_band import (
    RISK_PROFILE_BANDS,
    TOLERANCE_PP,
    assess,
    band_of,
    band_text,
)


def test_bands_come_from_authoritative_table():
    assert RISK_PROFILE_BANDS == {
        'conservative': (20.0, 40.0),
        'balanced': (40.0, 65.0),
        'aggressive': (65.0, 90.0),
    }
    assert band_of('balanced') == (40.0, 65.0)
    assert band_of('BALANCED') == (40.0, 65.0)
    assert band_of(None) is None
    assert band_of('unknown') is None
    assert band_text('balanced') == '目标 40%~65%'
    assert band_text(None) is None


def test_within_band_is_ok():
    out = assess(50.0, 'balanced')
    assert out['available'] is True
    assert out['level'] == 'ok'
    assert out['deviation_pp'] == 0.0
    assert out['profile_label'] == '平衡'
    assert out['band_text'] == '目标 40%~65%'


def test_boundaries_are_inclusive():
    # 正好在上下边界上 = 区间内
    assert assess(40.0, 'balanced')['level'] == 'ok'
    assert assess(65.0, 'balanced')['level'] == 'ok'


def test_small_deviation_is_watch_and_large_is_alert():
    # 高出 5.0 个百分点（正好 = 容差）= watch
    assert assess(70.0, 'balanced')['level'] == 'watch'
    # 高出 5.01 = alert
    out = assess(70.01, 'balanced')
    assert out['level'] == 'alert'
    assert out['deviation_pp'] == 5.01
    # 低于下限同样成立
    assert assess(35.0, 'balanced')['level'] == 'watch'
    assert assess(30.0, 'balanced')['level'] == 'alert'


def test_missing_risk_profile_is_unknown_not_ok():
    out = assess(50.0, None)
    assert out['available'] is False
    assert out['level'] == 'unknown'
    assert '未设置风险偏好' in out['reason']
    assert out['band'] is None


def test_missing_equity_pct_is_unknown_with_its_own_reason():
    out = assess(None, 'aggressive')
    assert out['available'] is False
    assert out['level'] == 'unknown'
    assert out['reason'] == '暂无穿透股票仓位数据'
    # 有偏好但没有仓位数据：仍应回显区间文案
    assert out['band_text'] == '目标 65%~90%'


def test_tolerance_constant_is_exposed_and_used():
    assert TOLERANCE_PP == 5.0
    # 从区间边界（上限 65）算起：65 + 5 = 70 是 watch，再高一点就是 alert
    assert assess(65.0 + TOLERANCE_PP, 'balanced')['level'] == 'watch'
    assert assess(65.0 + TOLERANCE_PP + 0.01, 'balanced')['level'] == 'alert'
