# -*- coding: utf-8 -*-
"""综合温度权重合成纯函数测试（#3568）。

钉两件事：
1. self_calc 反向（股债利差高=冷）——方向写反会让综合温度整体颠倒；
2. 缺源按 total_w 归一，而不是把缺失当 0（缺 3 个源时归一口径与当 0 结果差很多）。

概览实时值与历史回算共用本纯函数，这里钉住的就是两条消费路径共同的正确性。
"""

from datetime import date

from app.services.thermometer.composite_history import (
    _normalize_day,
    compute_composite_temperature,
)


def _all(**over):
    """6 源齐全的基准（self_calc 传原值 50 → 反向后仍 50）。"""
    base = {
        'fear': 50.0,
        'qieman': 50.0,
        'self_calc': 50.0,
        'jisilu_pe': 50.0,
        'youzhi': 50.0,
        'medium': 50.0,
    }
    base.update(over)
    return base


def test_all_sources_mid_returns_50():
    r = compute_composite_temperature(_all())
    assert r == {'value': 50.0, 'level': '适中'}


def test_self_calc_is_inverted():
    # 只给 self_calc=20（反向→80）：若方向写反会得到 20/偏低
    r = compute_composite_temperature(
        {
            'fear': None,
            'qieman': None,
            'self_calc': 20.0,
            'jisilu_pe': None,
            'youzhi': None,
            'medium': None,
        }
    )
    assert r == {'value': 80.0, 'level': '偏高'}


def test_missing_sources_normalize_by_total_weight():
    # 只给 fear=80 / qieman=40 / medium=20，权重和 .55：
    # 正确 (20+8+2)/.55=54.5；若把缺失当 0 会得到 30.0
    r = compute_composite_temperature(
        {
            'fear': 80.0,
            'qieman': 40.0,
            'self_calc': None,
            'jisilu_pe': None,
            'youzhi': None,
            'medium': 20.0,
        }
    )
    assert r['value'] == 54.5
    assert r['level'] == '适中'


def test_out_of_range_values_ignored():
    r = compute_composite_temperature(_all(fear=150.0, qieman=-1.0))
    # fear/qieman 越界被忽略，剩 4 源（self_calc 反向 50 + jisilu 50 + youzhi 50 + medium 50）
    assert r['value'] == 50.0


def test_normalize_day_handles_legacy_timestamp_string():
    """#3568：库内 36 行 collected_at 带时间戳，不能回退到今天。"""
    assert _normalize_day('2026-07-23 22:46:01.462513') == date(2026, 7, 23)
    assert _normalize_day(date(2026, 12, 10)) == date(2026, 12, 10)


def test_all_missing_returns_none():
    assert (
        compute_composite_temperature(
            _all(
                fear=None,
                qieman=None,
                self_calc=None,
                jisilu_pe=None,
                youzhi=None,
                medium=None,
            )
        )
        is None
    )
