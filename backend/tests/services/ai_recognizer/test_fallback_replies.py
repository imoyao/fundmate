# -*- coding: utf-8 -*-
"""兜底话术回归（GitHub #3830）：任何出口都不给空白回复，且说清「哪一步没跑成 → 数据没事 → 下一步」。

两条真机 Bad Case 在这里钉死：
1. 编程问题（``print('hello.world') 排查 + 写斐波那契代码``）→ 回复完全为空；
2. 行业指数追问（``不是应该查光伏行业吗？怎么去看工业指数了？``）→ 只有一句
   「这次分析没跑完，已经记到日志里了」，没说失败环节，也没给可执行动作。
"""

import pytest

from app.domains.agent.models import AgentSession
from app.services.ai_recognizer import agent_loop, fallback_replies, plan_executor, safety, tool_errors
from app.services.ai_recognizer import llm as llm_mod
from app.services.ai_recognizer.tools import ToolExecutor


def _decision_then(narrative: str):
    """决策轮选 get_assets_overview，叙事轮返回指定文本。"""

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        return narrative

    return fake


# ── Bad Case 1：编程问题不得是空回复 ──
def test_coding_question_blocked_before_model_with_actionable_reply(monkeypatch):
    """会话 371dbb26 原句：输入侧 S1 硬拦，零 token，且必须给可执行的下一步。

    判据从「模型空 content → 追问兜底」升级为「压根不进模型」：域外提问不命中任何
    工具域，预筛 fail-open 会装全量工具清单（实测 ~18k tokens/次），付完钱再拒答
    是最差结果。原有断言（非空 / 说明范围 / 给示例 / 落库一致）一条不减。
    """
    calls = {'n': 0}

    def fake(content, system_prompt, **kwargs):
        calls['n'] += 1
        return '{"action":"ask_clarification","missing_params":[]}'

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    session = AgentSession(session_id='coding_empty', user_id=1)
    out = agent_loop.run_agent("print('hello.world') 排查 + 写斐波那契代码", session)

    assert out['type'] == 'result'
    assert calls['n'] == 0, '域外求助不得付一次决策调用'
    text = out['content']
    assert text.strip(), '编程问题不得返回空回复'
    assert '不写代码' in text
    for scope in ('基金', '市场'):
        assert scope in text, f'应说明能查 {scope} 数据'
    assert '比如' in text, '应给出可照抄的问法示例'
    assert (session.messages[-1]['assistant'] or '').strip() == text


def test_parse_failure_clarify_is_never_empty(monkeypatch):
    """决策输出不可解析（非 JSON）同样不能落成空回复。

    输入改用本域提问：上面的编程原句已被 S1 前置拦，再用它验证解析兜底等于
    两个人各拦一半、谁都没测到——两条修复必须各自有独立判据。
    """

    def fake(content, system_prompt, **kwargs):
        return '抱歉，我没法处理这个问题'

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    out = agent_loop.run_agent('看看我的资产', AgentSession(session_id='parse', user_id=1))
    assert out['type'] == 'clarify'
    assert out['content'].strip()
    assert '再发一次' in out['content']
    assert '持仓' in out['content']


# ── Bad Case 2：失败文案不得只有「已记到日志」──
def test_tool_failure_text_has_step_data_and_next_action():
    """三档失败文案统一结构：失败环节（中文能力名）+ 数据无影响 + 可执行下一步。"""
    result = {
        'status': 'error',
        'msg': 'boom',
        'err_kind': tool_errors.INTERNAL,
        '_plan': {'trace_steps': [{'tool': 'get_fund_nav', 'status': 'error'}]},
    }
    expected_action = {
        tool_errors.BUSY: '再问一次',
        tool_errors.INVALID: '换个说法',
        tool_errors.INTERNAL: '再问一次',
    }
    for kind, action in expected_action.items():
        text = fallback_replies.tool_failure({**result, 'err_kind': kind}, 'get_assets_overview')
        assert '查询「净值」这一步没跑成' in text, f'{kind} 应点名失败环节（取 plan 末尾失败步）'
        assert '账本数据没有受影响' in text
        assert action in text
        assert 'sql' not in text.lower()


def test_needs_choice_prints_candidates_not_failure_copy():
    """多候选（#3844）不是故障：必须把候选念给用户，不能落成「查询没跑成」。

    这条接在 #3830 的兜底出口上——`tool_failure` 是最终用户文案的唯一出口，所以
    needs_choice 必须在它里面被识别，否则候选清单会被「已记到日志」吞掉。
    """
    result = {
        'status': 'needs_choice',
        'err_kind': tool_errors.NEEDS_CHOICE,
        'query': '易方达蓝筹精选',
        'candidates': [
            {'code': '110011', 'name': '易方达蓝筹精选混合A'},
            {'code': '005827', 'name': '易方达蓝筹精选混合C'},
        ],
    }
    text = fallback_replies.tool_failure(result, 'get_fund_profile')
    assert '110011' in text and '005827' in text
    assert '请说明是哪一个' in text
    assert '没跑成' not in text and '已记到日志' not in text


def test_industry_index_bad_case_end_to_end(monkeypatch):
    """2026-12-20 14:39 会话 0751674f：工具失败后不再是光秃秃一句「已记到日志」。"""

    def fake_tool(*args, **kwargs):
        return {'status': 'error', 'msg': 'unexpected NoneType', 'err_kind': tool_errors.INTERNAL}

    def fake_llm(content, system_prompt, **kwargs):
        return '{"action":"execute_tool","tool_name":"list_position_pnl","tool_params":{}}'

    monkeypatch.setattr(ToolExecutor, 'run', fake_tool)
    monkeypatch.setattr(llm_mod, 'call_llm', fake_llm)
    session = AgentSession(session_id='industry_index', user_id=1)
    out = agent_loop.run_agent('不是应该查光伏行业吗？怎么去看工业指数了？', session)

    assert out['type'] == 'error'
    text = out['content']
    assert text.strip()
    assert '查询「持仓盈亏明细」这一步没跑成' in text
    assert '账本数据没有受影响' in text
    assert '再问一次' in text or '重新提问' in text
    assert text != tool_errors.user_text(tool_errors.INTERNAL), '不得只剩旧模板话术'
    assert (session.messages[-1]['assistant'] or '') == text


def test_plan_param_injection_failure_actionable():
    """plan 参数注入失败归 INVALID，文案要点名是哪一步、并给「换个说法」的下一步。"""

    def fake_runner(name, params, server_ctx=None):
        return {'status': 'success', 'data': {'items': [{'symbol': 'A'}]}}

    plan = [
        {'tool': 'get_assets_overview'},
        {'tool': 'get_fund_nav', 'tool_params': {'symbol': {'$from_step': 0, 'path': 'rows.0.symbol'}}},
    ]
    result = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, fake_runner)
    assert result['status'] == 'error' and result['err_kind'] == tool_errors.INVALID

    text = fallback_replies.tool_failure(result, 'get_assets_overview')
    assert '查询「净值」这一步没跑成' in text
    assert '参数没对上' in text
    assert '账本数据没有受影响' in text
    assert '换个说法' in text
    assert '日志' not in text


# ── 其他出口：输出护栏 / 叙事空文本 ──
def test_narrative_empty_text_falls_back(monkeypatch):
    """叙事模型返回空白 → 仍必须有一句可行动的回复。"""
    monkeypatch.setattr(llm_mod, 'call_llm', _decision_then('   '))
    out = agent_loop.run_agent('看看我的资产', AgentSession(session_id='empty_narrative', user_id=1))
    assert out['type'] == 'result'
    assert out['content'].strip() == fallback_replies.NARRATIVE_FALLBACK


def test_narrative_fully_blocked_by_output_guard_stays_non_empty(monkeypatch):
    """输出护栏把整句替换成免责声明后仍非空（且不是原文）。"""
    monkeypatch.setattr(llm_mod, 'call_llm', _decision_then('建议你现在卖出。'))
    out = agent_loop.run_agent('看看我的资产', AgentSession(session_id='blocked_narrative', user_id=1))
    assert out['type'] == 'result'
    assert out['content'].strip()
    assert '不提供买卖建议' in out['content']
    assert '建议你现在卖出' not in out['content']


@pytest.mark.parametrize(
    'text',
    [
        fallback_replies.CLARIFY_SCOPE_FALLBACK,
        fallback_replies.CLARIFY_PARSE_FALLBACK,
        fallback_replies.NARRATIVE_FALLBACK,
        *(
            fallback_replies.tool_failure({'err_kind': kind}, None)
            for kind in (tool_errors.BUSY, tool_errors.INVALID, tool_errors.INTERNAL)
        ),
    ],
)
def test_fallback_texts_pass_output_guard_unmodified(text):
    """兜底话术自身不能撞输出护栏（否则用户看到的是免责声明而不是指引）。"""
    verdict = safety.filter_output(text, used_tools=False)
    assert verdict.blocked is False, f'兜底话术命中 {verdict.hit_rules}：{text}'
    assert verdict.sanitized == text
