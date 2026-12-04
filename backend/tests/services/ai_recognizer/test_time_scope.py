# -*- coding: utf-8 -*-
"""工具边界的相对时间归一化（``ai_recognizer/time_scope``）。

三条裁决各自有用例：period 优先于模型算的日期、只给日期时降级为 custom 但必须校验、
缺省端点保留「全期」语义。最后一条集成用例走 ``ToolExecutor.run``，钉住「工具
成功结果里带 time_scope」——叙事轮就是靠它不自己推日期。
"""

from datetime import date

import pytest

from app.services.ai_recognizer import time_scope
from app.services.ai_recognizer import tools as tools_mod
from app.services.ai_recognizer.tools import ToolExecutor

TODAY = date(2026, 12, 4)


@pytest.fixture
def fixed_today(monkeypatch):
    monkeypatch.setattr(time_scope, 'today_shanghai', lambda: TODAY)
    return TODAY


# ── 归一化 ──────────────────────────────────────────────────────────────────


def test_non_date_tool_is_passed_through(fixed_today):
    params, scope = time_scope.normalize('get_fund_nav', {'fund_codes': ['110011']})
    assert params == {'fund_codes': ['110011']}
    assert scope is None


def test_no_time_params_keeps_tool_default(fixed_today):
    """两端都不给 = 工具自己的缺省区间（多数是全期），不得改写成「今天」。"""
    params, scope = time_scope.normalize('get_trading_behavior', {'symbol': '110011'})
    assert params == {'symbol': '110011'}
    assert scope is None


def test_period_is_expanded_and_removed_from_params(fixed_today):
    params, scope = time_scope.normalize('get_trading_behavior', {'period': 'last_month'})
    assert params == {'start_date': '2026-11-01', 'end_date': '2026-11-30'}
    assert 'period' not in params
    assert scope == {
        'period': 'last_month',
        'label': '上月',
        'start_date': '2026-11-01',
        'end_date': '2026-11-30',
        'today': '2026-12-04',
        'normalized': True,
        'ignored': [],
    }


def test_period_wins_over_model_computed_dates(fixed_today):
    """模型同时给了 period 和日期：以 period 为准，丢弃日期并留痕。

    这条是「不再让模型做日期算术」的核心判据——它算的 09-01 会被服务端的 09-05 覆盖。
    """
    params, scope = time_scope.normalize(
        'get_portfolio_vs_benchmark',
        {'period': 'last_3_months', 'start_date': '2026-09-01', 'end_date': '2026-12-04'},
    )
    assert params == {'start_date': '2026-09-05', 'end_date': '2026-12-04'}
    assert scope['ignored'] == ['end_date', 'start_date']
    assert scope['normalized'] is True


def test_dates_without_period_are_validated_but_marked_unnormalized(fixed_today):
    """兼容路径：只给日期仍可用（用户原话给了绝对日期），但标记 normalised=False。

    这个布尔是评测信号：它非 False 的轮次仍依赖模型算术，属需要继续收敛的形态。
    """
    params, scope = time_scope.normalize(
        'get_return_attribution', {'start_date': '2025-03-01', 'end_date': '2025-06-30'}
    )
    assert params == {'start_date': '2025-03-01', 'end_date': '2025-06-30'}
    assert scope['normalized'] is False
    assert scope['period'] is None


def test_open_ended_range_keeps_meaning(fixed_today):
    """只给 end：起点缺省仍是「全期」，不能被补成今天。"""
    params, scope = time_scope.normalize('get_return_attribution', {'end_date': '2025-06-30'})
    assert params == {'end_date': '2025-06-30'}
    assert scope['start_date'] is None
    assert scope['normalized'] is False


def test_custom_requires_explicit_dates(fixed_today):
    with pytest.raises(ValueError, match='必须同时给出'):
        time_scope.normalize('get_trading_behavior', {'period': 'custom'})


def test_custom_accepts_explicit_dates(fixed_today):
    params, scope = time_scope.normalize(
        'get_trading_behavior', {'period': 'custom', 'start_date': '2025-03-01', 'end_date': '2025-06-30'}
    )
    assert params == {'start_date': '2025-03-01', 'end_date': '2025-06-30'}
    assert scope['period'] == 'custom'


def test_unknown_period_is_rejected(fixed_today):
    with pytest.raises(ValueError, match='未知时间口径'):
        time_scope.normalize('get_trading_behavior', {'period': 'last_2_months'})


def test_future_end_is_rejected(fixed_today):
    with pytest.raises(ValueError, match='未来数据'):
        time_scope.normalize('get_trading_behavior', {'start_date': '2026-01-01', 'end_date': '2027-01-01'})


# ── 叙事口径 ────────────────────────────────────────────────────────────────


def test_describe_renders_resolved_range(fixed_today):
    _, scope = time_scope.normalize('get_trading_behavior', {'period': 'last_month'})
    assert time_scope.describe(scope) == '本次统计区间：上月（2026-11-01 至 2026-11-30）。'


def test_describe_is_empty_for_none(fixed_today):
    assert time_scope.describe(None) == ''


# ── 与工具执行器的接线 ──────────────────────────────────────────────────────


def test_executor_attaches_time_scope_and_passes_resolved_dates(fixed_today, monkeypatch):
    """``ToolExecutor.run`` 必须：① 把解析后的日期交给实现函数；② 回传 time_scope。"""
    seen = {}

    def fake_impl(params):
        seen.update(params)
        return {'available': True}

    monkeypatch.setitem(tools_mod._FUNCTION_MAP, 'get_trading_behavior', fake_impl)
    out = ToolExecutor.run('get_trading_behavior', {'period': 'last_quarter'})

    assert out['status'] == 'success'
    assert seen == {'start_date': '2026-07-01', 'end_date': '2026-09-30'}
    assert out['time_scope']['period'] == 'last_quarter'


def test_executor_reports_invalid_as_retryable(fixed_today, monkeypatch):
    """非法区间要走 err_kind=invalid（模型据此改参数），而不是 internal。"""

    def fake_impl(params):  # pragma: no cover - 不应被调用
        raise AssertionError('非法区间不得进入实现函数')

    monkeypatch.setitem(tools_mod._FUNCTION_MAP, 'get_trading_behavior', fake_impl)
    out = ToolExecutor.run('get_trading_behavior', {'period': 'custom', 'start_date': '2025-06-01'})

    assert out['status'] == 'error'
    assert out['err_kind'] == 'invalid'


def test_non_date_tool_result_has_no_time_scope_key(fixed_today, monkeypatch):
    """无时间口径的工具，成功结果与改造前逐键一致（不多一个 None 键）。"""
    monkeypatch.setitem(tools_mod._FUNCTION_MAP, 'get_fund_nav', lambda params: {'items': []})
    out = ToolExecutor.run('get_fund_nav', {'fund_codes': ['110011']})
    assert out == {'status': 'success', 'data': {'items': []}}


# ── prompt 静态段 ──────────────────────────────────────────────────────────


def test_period_table_covers_every_period_but_custom():
    table = time_scope.period_table()
    for key in time_scope.relative_time.PERIOD_KEYS:
        if key == 'custom':
            assert 'custom=' not in table
            continue
        assert '%s=' % key in table, '时间区间表漏了 %s' % key


def test_period_table_forbids_model_date_arithmetic():
    table = time_scope.period_table()
    assert '不要自己计算日期' in table
    assert 'last_3_months' in table and '近 90 天' in table


def test_period_table_asks_back_when_span_is_ambiguous():
    """「最近 / 这段时间」无跨度时必须追问，不得代选口径（owner 裁定 2026-12-04）。

    为什么这不是措辞小事：无跨度的「最近赚了多少」是歧义句，模型若默默挑
    ``last_3_months``，用户看到的仍是一个精确到分的百分比——他没有任何线索知道
    那是「近三月」而不是「今年以来」，也就不会去纠正。猜口径的错误比追问更贵。
    """
    table = time_scope.period_table()
    assert 'ask_clarification' in table, '无跨度口径必须要求追问'
    # 反向：不得留下「没有明确跨度时用 last_3_months」这类兜底句（回退即红）
    assert '没有明确跨度时用 last_3_months' not in table
