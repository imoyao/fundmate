# -*- coding: utf-8 -*-
"""相对时间归一化的口径判据（``app/core/relative_time``）。

这里钉的不是「函数能跑」，而是**每一个口径的边界**：跨年、跨季、月末钳位、闰年、
ISO 周边界。这些位置差一天，收益数字几乎看不出，所以必须逐个固定 ``today`` 断言。
"""

from datetime import date

import pytest

from app.core import relative_time as rt

#: 统一的锚点：2026-12-04 是周五，且处在 Q4 / 年末，能同时暴露跨月与跨季问题
TODAY = date(2026, 12, 4)


def _span(period, today=TODAY):
    return rt.resolve(period, today)


# ── 基础周期：自然月 / 季度 / 年 ──────────────────────────────────────────────


def test_this_month_runs_from_first_day_to_today():
    assert _span('this_month').as_params == {'start_date': '2026-12-01', 'end_date': '2026-12-04'}


def test_last_month_is_a_complete_natural_month():
    """上月是**整月**（11-01 至 11-30），不是「上月同日」。"""
    assert _span('last_month').as_params == {'start_date': '2026-11-01', 'end_date': '2026-11-30'}


def test_last_month_crosses_year_boundary():
    assert rt.resolve('last_month', date(2026, 1, 15)).as_params == {
        'start_date': '2025-12-01',
        'end_date': '2025-12-31',
    }


def test_this_quarter_and_last_quarter_are_natural_quarters():
    assert _span('this_quarter').as_params == {'start_date': '2026-10-01', 'end_date': '2026-12-04'}
    assert _span('last_quarter').as_params == {'start_date': '2026-07-01', 'end_date': '2026-09-30'}
    # Q1 的上季度要跨年
    assert rt.resolve('last_quarter', date(2026, 2, 10)).as_params == {
        'start_date': '2025-10-01',
        'end_date': '2025-12-31',
    }


def test_this_year_and_last_year():
    assert _span('this_year').as_params == {'start_date': '2026-01-01', 'end_date': '2026-12-04'}
    assert _span('last_year').as_params == {'start_date': '2025-01-01', 'end_date': '2025-12-31'}


# ── 滚动窗口：天 vs 日历月 ──────────────────────────────────────────────────


def test_last_n_days_include_today():
    """「近 7 天」含今天共 7 天（today-6 .. today），不是 today-7。"""
    assert _span('last_7_days').as_params == {'start_date': '2026-11-28', 'end_date': '2026-12-04'}
    assert _span('last_30_days').as_params == {'start_date': '2026-11-05', 'end_date': '2026-12-04'}
    assert _span('last_90_days').as_params == {'start_date': '2026-09-06', 'end_date': '2026-12-04'}


def test_last_3_months_is_calendar_months_not_90_days():
    """「近 3 个月」= 往前 3 个日历月的**次一日**到今天，与 90 天窗口是两回事。

    today=2026-12-04 → 2026-09-05..2026-12-04（91 天）；
    若误写成 90 天窗口会得到 2026-09-06，差一天且全年每天都差一天。
    """
    assert _span('last_3_months').as_params == {'start_date': '2026-09-05', 'end_date': '2026-12-04'}
    assert _span('last_6_months').as_params == {'start_date': '2026-06-05', 'end_date': '2026-12-04'}
    assert _span('last_12_months').as_params == {'start_date': '2025-12-05', 'end_date': '2026-12-04'}


def test_last_3_months_crosses_year_and_clamps_month_end():
    """两个坑同时踩：跨年 + 起点落在短月。

    today=2024-03-31 → shift(-3) = 2023-12-31 → 起点 2024-01-01。
    """
    assert rt.resolve('last_3_months', date(2024, 3, 31)).as_params == {
        'start_date': '2024-01-01',
        'end_date': '2024-03-31',
    }


def test_shift_months_clamps_to_month_end():
    assert rt.shift_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
    assert rt.shift_months(date(2024, 3, 31), -1) == date(2024, 2, 29)  # 闰年
    assert rt.shift_months(date(2026, 1, 31), -1) == date(2025, 12, 31)
    assert rt.shift_months(date(2026, 5, 31), 1) == date(2026, 6, 30)


def test_week_windows_use_iso_monday():
    """2026-12-04 是周五 → 本周 11-30 起；上周 11-23..11-29。"""
    assert _span('this_week').as_params == {'start_date': '2026-11-30', 'end_date': '2026-12-04'}
    assert _span('last_week').as_params == {'start_date': '2026-11-23', 'end_date': '2026-11-29'}
    # 周一当天：本周只有一天，上周仍是完整 7 天
    assert rt.resolve('this_week', date(2026, 11, 30)).as_params == {
        'start_date': '2026-11-30',
        'end_date': '2026-11-30',
    }
    assert rt.resolve('last_week', date(2026, 11, 30)).as_params == {
        'start_date': '2026-11-23',
        'end_date': '2026-11-29',
    }


def test_today_and_yesterday_are_single_day_spans():
    assert _span('today').as_params == {'start_date': '2026-12-04', 'end_date': '2026-12-04'}
    assert _span('yesterday').as_params == {'start_date': '2026-12-03', 'end_date': '2026-12-03'}


# ── custom：显式日期必须显式校验 ────────────────────────────────────────────


def test_custom_accepts_valid_explicit_range():
    span = rt.resolve('custom', TODAY, '2025-03-01', '2025-06-30')
    assert span.as_params == {'start_date': '2025-03-01', 'end_date': '2025-06-30'}


@pytest.mark.parametrize(
    'start,end,keyword',
    [
        ('2025-06-30', '2025-03-01', '晚于'),
        ('2025-01-01', '2026-12-05', '未来数据'),
        ('1989-12-31', '2025-01-01', '最早支持日期'),
        ('2025/03/01', '2025-06-30', 'YYYY-MM-DD'),
    ],
)
def test_custom_rejects_illegal_ranges(start, end, keyword):
    """不静默纠正：截断 end 会让人以为未来数据可查，截断 start 会掩盖笔误。"""
    with pytest.raises(ValueError, match=keyword):
        rt.resolve('custom', TODAY, start, end)


def test_custom_requires_both_endpoints():
    with pytest.raises(ValueError, match='必须同时给出'):
        rt.resolve('custom', TODAY, '2025-03-01', None)


def test_unknown_period_lists_valid_values():
    with pytest.raises(ValueError, match='可选值'):
        rt.resolve('last_2_months', TODAY)


# ── 结构守卫：新增口径必须同时实现 ──────────────────────────────────────────


def test_every_declared_period_is_implemented():
    """``PERIOD_LABELS`` 是 prompt / schema / 校验的三处单一真源。

    新增一个键却忘了在 ``resolve`` 里实现，只会在线上某次提问时炸；这条用例把它
    提前到测试期（历史上「口径表加了、分支没加」正是靠这种守卫才不再复发）。
    """
    for key in rt.PERIOD_KEYS:
        if key == rt.CUSTOM:
            continue
        span = rt.resolve(key, TODAY)
        assert span.start <= span.end
        assert span.end <= TODAY
        assert span.period == key
        assert span.label


def test_open_range_validation_keeps_all_period_semantics():
    """缺省一端仍可用（全期语义），但有值的一端必须合法。"""
    rt.validate_open_range(TODAY, None, None)  # 两端都缺省：合法
    rt.validate_open_range(TODAY, '2025-01-01', None)
    rt.validate_open_range(TODAY, None, '2025-12-31')
    with pytest.raises(ValueError, match='未来数据'):
        rt.validate_open_range(TODAY, None, '2027-01-01')
    with pytest.raises(ValueError, match='晚于'):
        rt.validate_open_range(TODAY, '2025-06-01', '2025-01-01')


def test_describe_renders_single_day_without_dash():
    assert rt.resolve('today', TODAY).describe() == '今天（2026-12-04）'
    assert rt.resolve('last_month', TODAY).describe() == '上月（2026-11-01 至 2026-11-30）'
