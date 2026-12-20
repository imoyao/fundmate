# -*- coding: utf-8 -*-
"""loop_guard 防打转护栏的单测（纯函数，不依赖 mock LLM）。

覆盖四件事：
1. 两层指纹的连击 / 重置语义（同指纹累计、异指纹清零）；
2. ``is_retry`` 不累计连击——单轮内工具失败后的原样重发是正常收敛路径；
3. G3 白名单放行 ``loop`` 键（防打转计数随会话落库的前置条件）；
4. plan 形态指纹与「换提问清零」（CNB #1808：空指纹 + 计数不清零会把会话锁死）。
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


# ── plan 形态指纹（2026-12-20，源 https://github.com/imoyao/fundmate/issues/3823）──
def _plan_action(steps, q='查基本面、风险和估值'):
    return {'action': 'execute_tool', 'plan': steps}


def _step(tool, params=None):
    return {'tool': tool, 'tool_params': params or {}}


PLAN_A = [_step('get_stock_fundamentals', {'symbol': '601012'}), _step('wind_index_valuation')]
PLAN_B = [_step('get_stock_fundamentals', {'symbol': '601012'}), _step('get_assets_overview')]


def test_plan_same_three_turns_blocks():
    """同一 plan 连续 3 轮 → 第 3 轮拦截（plan 形态也要有指纹，不能是空指纹）。"""
    state: dict = {}
    assert loop_guard.check(state, _plan_action(PLAN_A), question='q') is None
    assert loop_guard.check(state, _plan_action(PLAN_A), question='q') is None
    verdict = loop_guard.check(state, _plan_action(PLAN_A), question='q')
    assert verdict and 'get_stock_fundamentals' in verdict


def test_different_plans_do_not_accumulate():
    """不同 plan 不累计连击——旧实现两者都是空指纹 99b7882e3884，三轮就锁死会话。"""
    from app.services.ai_recognizer import loop_guard_keys as keys

    assert keys.action_fp(_plan_action(PLAN_A)) != keys.action_fp(_plan_action(PLAN_B))
    state: dict = {}
    assert loop_guard.check(state, _plan_action(PLAN_A), question='q') is None
    assert loop_guard.check(state, _plan_action(PLAN_B), question='q') is None
    assert state['loop']['fp_n'] == 1
    assert loop_guard.check(state, _plan_action(PLAN_A), question='q') is None
    assert state['loop']['fp_n'] == 1


def test_plan_fingerprint_differs_from_single_tool():
    """同参数的单工具与 plan 不撞键（形态变了也是换了动作）。"""
    from app.services.ai_recognizer import loop_guard_keys as keys

    single = _tool_action('get_assets_overview')
    plan = _plan_action([_step('get_assets_overview')])
    assert keys.action_fp(single) != keys.action_fp(plan)


def test_plan_verdict_uses_real_tool_names_not_none():
    """拦截文案用真实工具名，不得出现（None）。"""
    state: dict = {}
    for _ in range(2):
        loop_guard.check(state, _plan_action(PLAN_A), question='q')
    verdict = loop_guard.check(state, _plan_action(PLAN_A), question='q')
    assert verdict and 'None' not in verdict
    assert 'get_stock_fundamentals' in verdict and 'wind_index_valuation' in verdict


def test_question_change_resets_streak():
    """换提问清零连击：护栏只该拦「同一问题的无进展重复」。"""
    state: dict = {}
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第一问') is None
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第一问') is None
    assert state['loop']['fp_n'] == 2
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第二问') is None
    assert state['loop']['fp_n'] == 1

    # 拦一次之后，用户按提示换问法必须真的能恢复（否则会话永久锁死）
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第二问') is None
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第二问') is not None
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第三问') is None


def test_legacy_loop_state_without_question_resets():
    """老会话的 state['loop'] 没有提问指纹 → 自动归零（换算法不锁死存量会话）。"""
    state: dict = {'loop': {'fp': '99b7882e3884', 'fp_n': 3, 'sig': None, 'clar_n': 0}}
    assert loop_guard.check(state, _plan_action(PLAN_A), question='第一问') is None
    assert state['loop']['fp_n'] == 1
