# -*- coding: utf-8 -*-
"""报告页图表序列的基准对齐（2026-12-27 用户实测：基准线在图上消失）。"""

from datetime import date, timedelta

from app.services.manager.manager_report import MAX_POINTS, _pair_index_series


def _days(n: int, start: date = date(2016, 1, 1)):
    return [start + timedelta(days=i) for i in range(n)]


def test_pair_index_series_aligns_and_thins_together_after_offset_start():
    """两序列各自抽稀会步长错位（实测 nav 813 点 / bench 810 点交集仅 124 点）；
    对齐后抽稀必须同日期、等长，基准不再整段缺失。"""
    nav_days = _days(2500)
    # 基准比净值晚一天开始：各自 _thin 时起点差一天 => 步长整体错位
    bench_days = _days(2500, date(2016, 1, 2))
    nav_points = [(d, 1.0 + i * 0.001) for i, d in enumerate(nav_days)]
    bench_points = [(d, 100.0 + i * 0.01) for i, d in enumerate(bench_days)]

    nav, bench = _pair_index_series(nav_points, bench_points)

    assert nav and len(nav) == len(bench)
    assert [d for d, _ in nav] == [d for d, _ in bench]
    assert len(nav) <= MAX_POINTS + 1
    assert nav[0][0] == nav_days[1]  # 基准首日之前没有基准值，该点不画
    assert nav[0][1] == 1.0
    assert bench[0][1] == 1.0


def test_pair_index_series_uses_last_known_bench_value_as_of():
    """基金有净值、指数当日缺值时沿用最近一个基准日收盘，不补 0 也不丢点。"""
    nav_days = [date(2016, 1, 1) + timedelta(days=i) for i in range(5)]
    nav_points = [(d, v) for d, v in zip(nav_days, [100.0, 101.0, 102.0, 103.0, 104.0])]
    bench_points = [(date(2016, 1, 3), 10.0), (date(2016, 1, 5), 12.0)]

    nav, bench = _pair_index_series(nav_points, bench_points)

    assert [d for d, _ in nav] == nav_days[2:]
    assert [round(v, 6) for _, v in nav] == [1.0, round(103 / 102, 6), round(104 / 102, 6)]
    assert [round(v, 6) for _, v in bench] == [1.0, 1.0, 1.2]


def test_pair_index_series_without_bench_still_returns_nav():
    nav_days = _days(3)
    nav_points = [(d, v) for d, v in zip(nav_days, [2.0, 2.2, 2.4])]
    nav, bench = _pair_index_series(nav_points, [])
    assert len(nav) == 3 and bench == []
    assert nav[0][1] == 1.0
