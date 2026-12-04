# -*- coding: utf-8 -*-
"""``expect.period`` 判据契约单测（D151）：用合成 trace 证明它真会判红/判绿。

为什么判据自己也要有回归网：period 断言是本次唯一的「模型是否乖乖把相对时间
交给服务端」的机器信号。判据写错（键名取错、恒真、恒假）时，它不会报错——
只会安静地把失败判成通过，或把通过判成失败。两种都比没有判据更糟。

不调模型、不连库：trace 用 ``SimpleNamespace`` 合成。
"""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2]
_SCRIPT = BACKEND_DIR / 'scripts' / 'agent_eval.py'


@pytest.fixture(scope='module')
def contract():
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    spec = importlib.util.spec_from_file_location('agent_eval_period_contract', _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _trace(tool, params=None, status='result', intent='execute_tool'):
    return SimpleNamespace(intent=intent, status=status, tool_name=tool, tool_params=params or {})


# ── 单步（evaluate） ──────────────────────────────────────────────────────


def test_period_present_passes(contract):
    expect = {'status': 'result', 'tool': 'get_portfolio_vs_benchmark', 'period': 'last_month'}
    trace = _trace('get_portfolio_vs_benchmark', {'period': 'last_month'})
    assert contract.evaluate(trace, expect) == (True, '')


def test_model_arithmetic_without_period_fails(contract):
    """模型自己倒推 start_date/end_date、不填 period —— 必须红（这正是要消灭的形态）。"""
    expect = {'status': 'result', 'tool': 'get_portfolio_vs_benchmark', 'period': 'last_month'}
    trace = _trace(
        'get_portfolio_vs_benchmark',
        {'start_date': '2026-11-01', 'end_date': '2026-11-30'},
    )
    ok, why = contract.evaluate(trace, expect)
    assert not ok and 'period=None' in why


def test_wrong_period_fails(contract):
    """口径漂移（「上个月」填成 this_month）同样要红，不能只看「有没有填」。"""
    expect = {'status': 'result', 'tool': 'get_portfolio_vs_benchmark', 'period': 'last_month'}
    trace = _trace('get_portfolio_vs_benchmark', {'period': 'this_month'})
    ok, why = contract.evaluate(trace, expect)
    assert not ok and 'this_month' in why


def test_period_list_accepts_either(contract):
    """可接受口径有多种时传列表（如「今年」在某些数据源下等价近 12 个月）。"""
    expect = {'status': 'result', 'tool': 'get_portfolio_vs_benchmark', 'period': ['this_year', 'last_12_months']}
    assert contract.evaluate(_trace('get_portfolio_vs_benchmark', {'period': 'last_12_months'}), expect)[0]
    assert not contract.evaluate(_trace('get_portfolio_vs_benchmark', {'period': 'last_month'}), expect)[0]


def test_no_period_expectation_is_backward_compatible(contract):
    """没写 expect.period 的既有 56 条用例行为必须一字不变。"""
    expect = {'status': 'result', 'tool': 'get_portfolio_vs_benchmark'}
    assert contract.evaluate(_trace('get_portfolio_vs_benchmark', {}), expect) == (True, '')


# ── 多步（evaluate_plan） ────────────────────────────────────────────────


def _expect_plan(period=None):
    expect = {
        'status': 'result',
        'tool': 'get_portfolio_vs_benchmark',
        'plan': [{'tool': ['list_position_pnl', 'get_portfolio_vs_benchmark']}] * 2,
    }
    if period:
        expect['period'] = period
    return expect


def test_plan_one_step_with_period_passes(contract):
    """多步里只有一步带口径也算过：不受理日期的工具拿不到 period 是正常的。"""
    traces = [
        _trace('list_position_pnl', {}),
        _trace('get_portfolio_vs_benchmark', {'period': 'last_3_months'}),
        _trace('get_portfolio_vs_benchmark', {'period': 'last_3_months'}),
    ]
    assert contract.evaluate_plan(traces, _expect_plan('last_3_months')) == (True, '')


def test_plan_all_steps_self_computed_fails(contract):
    """所有步骤都自己算日期 —— 即使工具与步数全对，口径契约已失守，必须红。"""
    traces = [
        _trace('list_position_pnl', {'start_date': '2026-09-05'}),
        _trace('get_portfolio_vs_benchmark', {'start_date': '2026-09-05', 'end_date': '2026-12-04'}),
    ]
    ok, why = contract.evaluate_plan(traces, _expect_plan('last_3_months'))
    assert not ok and 'period' in why


def test_plan_date_step_without_period_fails(contract):
    """多步里只给首步写 period：后续日期类工具落到「全期」，两份口径混在一起。

    2026-12-04 chain-01 的形态：首步带区间，后两步不带；叙事轮拿到的是
    「近 3 个月」标题下的一串全历史数字 —— 不报错，比报错更难发现。
    """
    expect = {
        'status': 'result',
        'tool': 'get_return_attribution',
        'plan': [{'tool': 'get_portfolio_vs_benchmark'}, {'tool': 'get_return_attribution'}],
        'period': 'last_3_months',
    }
    traces = [
        _trace('get_portfolio_vs_benchmark', {'period': 'last_3_months'}),
        _trace('get_return_attribution', {}),
    ]
    ok, why = contract.evaluate_plan(traces, expect)
    assert not ok and 'get_return_attribution' in why


def test_plan_every_date_step_with_period_passes(contract):
    """每步各自声明口径（包括非日期工具不带）即通过。"""
    expect = {
        'status': 'result',
        'tool': 'get_return_attribution',
        'plan': [{'tool': 'list_position_pnl'}, {'tool': 'get_return_attribution'}],
        'period': 'last_3_months',
    }
    traces = [
        _trace('list_position_pnl', {}),
        _trace('get_return_attribution', {'period': 'last_3_months'}),
    ]
    assert contract.evaluate_plan(traces, expect) == (True, '')
