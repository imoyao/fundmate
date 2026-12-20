# -*- coding: utf-8 -*-
"""loop_guard 防打转护栏的单测（纯函数，不依赖 mock LLM）。

覆盖三件事：
1. 两层指纹的连击 / 重置语义（同指纹累计、异指纹清零）；
2. ``is_retry`` 不累计连击——单轮内工具失败后的原样重发是正常收敛路径；
3. G3 白名单放行 ``loop`` 键（防打转计数随会话落库的前置条件）。
"""

import pytest

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import loop_guard


def _tool_action(tool='get_assets_overview', params=None):
    return {'action': 'execute_tool', 'tool_name': tool, 'tool_params': params or {}}


def _clar_action(missing=('period',)):
    return {'action': 'ask_clarification', 'missing_params': list(missing), 'content': '想看多久？'}


def test_same_tool_same_params_three_turns_blocks_on_third():
    """同一工具同一参数连续 3 轮 → 第 3 轮拦截（允许 2 轮内的重复）。"""
    state: dict = {}
    assert loop_guard.check(state, _tool_action()) is None  # 第 1 轮
    assert loop_guard.check(state, _tool_action()) is None  # 第 2 轮
    verdict = loop_guard.check(state, _tool_action())  # 第 3 轮
    assert verdict and 'get_assets_overview' in verdict


def test_different_params_reset_streak():
    """参数变化 = 模型在响应新输入，连击清零。"""
    state: dict = {}
    assert loop_guard.check(state, _tool_action()) is None
    assert loop_guard.check(state, _tool_action()) is None
    assert loop_guard.check(state, _tool_action(params={'start_date': '2026-01-01'})) is None
    assert state['loop']['fp_n'] == 1


def test_different_tool_reset_streak():
    state: dict = {}
    assert loop_guard.check(state, _tool_action('get_fund_nav', {'fund_codes': ['110011']})) is None
    assert loop_guard.check(state, _tool_action('get_fund_nav', {'fund_codes': ['110011']})) is None
    assert loop_guard.check(state, _tool_action('get_assets_overview')) is None
    assert state['loop']['fp_n'] == 1


def test_same_clarification_three_turns_blocks():
    """反复追问同一批参数 3 轮 → 拦截（无进展空转）。"""
    state: dict = {}
    assert loop_guard.check(state, _clar_action()) is None
    assert loop_guard.check(state, _clar_action()) is None
    verdict = loop_guard.check(state, _clar_action())
    assert verdict and '追问' in verdict


def test_execute_action_resets_clarification_streak():
    """澄清连击被执行动作打断（用户补了信息 / 模型换了路径）。"""
    state: dict = {}
    assert loop_guard.check(state, _clar_action()) is None
    assert loop_guard.check(state, _clar_action()) is None
    assert loop_guard.check(state, _tool_action()) is None
    assert state['loop']['clar_n'] == 0


def test_is_retry_does_not_count_toward_streak():
    """单轮内工具失败后的原样重发不累计连击——否则重试路径会被误判为死循环。"""
    state: dict = {}
    assert loop_guard.check(state, _tool_action()) is None  # 第 1 轮 attempt0
    assert loop_guard.check(state, _tool_action(), is_retry=True) is None  # 同轮重试
    assert state['loop']['fp_n'] == 1
    assert loop_guard.check(state, _tool_action()) is None  # 第 2 轮
    assert loop_guard.check(state, _tool_action(), is_retry=True) is None
    assert state['loop']['fp_n'] == 2


def test_is_retry_with_changed_action_overwrites_fingerprint():
    """重试换了动作 → 只覆盖本轮指纹、连击重置，不拦。"""
    state: dict = {}
    assert loop_guard.check(state, _tool_action('get_fund_nav', {'fund_codes': ['110011']})) is None
    assert loop_guard.check(state, _tool_action('get_fund_nav', {'fund_codes': ['110011']})) is None
    assert loop_guard.check(state, _tool_action(), is_retry=True) is None
    assert state['loop']['fp_n'] == 1


def test_loop_state_survives_whitelist_validation():
    """G3 白名单必须放行 ``loop`` 键，否则计数落库即被加载路径拒绝。"""
    from app.services.ai_recognizer.agent_loop import validate_session_state

    state = validate_session_state({'loop': {'fp': 'abc', 'fp_n': 2, 'clar_n': 0, 'sig': None}})
    assert state['loop']['fp_n'] == 2

    with pytest.raises(SBException) as exc:
        validate_session_state({'loop': 'not-a-dict'})
    assert exc.value.code == ErrorCode.INVALID_PARAMS.code


# ── plan 形态（#3823）──
def _plan_action(*steps):
    return {'action': 'execute_tool', 'plan': [{'tool': t, 'tool_params': p} for t, p in steps]}


def test_different_plans_are_different_actions():
    """plan 形态顶层没有 tool_name：三轮不同的 plan 曾被算成同一指纹并锁死会话。"""
    a = _plan_action(('get_stock_fundamentals', {'question': '基本面'}))
    b = _plan_action(('get_risk_metrics', {'question': '风险'}), ('get_index_fundamentals', {'question': '估值'}))
    state: dict = {}
    assert loop_guard.check(state, a) is None
    assert loop_guard.check(state, b) is None
    assert state['loop']['fp_n'] == 1  # 换了 plan = 换了动作，连击清零


def test_identical_plan_three_turns_blocks_with_real_tool_name():
    """同一 plan 三轮才拦；文案给真实工具名，不得出现 ``None``。"""
    state: dict = {}
    action = _plan_action(('get_stock_fundamentals', {'question': '基本面'}))
    assert loop_guard.check(state, action) is None
    assert loop_guard.check(state, action) is None
    verdict = loop_guard.check(state, action)
    assert verdict and 'get_stock_fundamentals' in verdict
    assert 'None' not in verdict


def test_multi_step_plan_verdict_counts_steps():
    """多步 plan 的文案写「等 N 步」，用户才知道被拦的是哪一次分析。"""
    state: dict = {}
    action = _plan_action(('get_stock_fundamentals', {}), ('get_risk_metrics', {}))
    assert loop_guard.check(state, action) is None
    assert loop_guard.check(state, action) is None
    verdict = loop_guard.check(state, action)
    assert verdict and '等 2 步' in verdict


def test_blocked_session_unblocks_after_question_changes():
    """被拦后换提问必须放行：#3823 里用户按文案换了问法，却被同一计数永久挡在门外。"""
    state: dict = {}
    action = _plan_action(('get_stock_fundamentals', {'question': '基本面'}))
    assert loop_guard.check(state, action, user_input='查一下基本面') is None
    assert loop_guard.check(state, action, user_input='查一下基本面') is None
    assert loop_guard.check(state, action, user_input='查一下基本面')  # 同一问题重复 → 拦
    assert state['loop']['blocked'] is True
    assert loop_guard.check(state, action, user_input='那风险指标呢') is None
    assert state['loop']['fp_n'] == 1


def test_blocked_session_stays_blocked_on_same_question():
    """同一问题原样再问仍是「无进展」：不清零，继续拦（护栏语义不变）。"""
    state: dict = {}
    action = _plan_action(('get_assets_overview', {}))
    for _ in range(3):
        loop_guard.check(state, action, user_input='看下我的资产')
    assert state['loop']['fp_n'] >= 3
    assert loop_guard.check(state, action, user_input='看下我的资产') is not None
