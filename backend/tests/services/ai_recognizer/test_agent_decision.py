# -*- coding: utf-8 -*-
"""决策轮二次注入（``agent_decision.run_turn``）回归网。

背景：按域预筛会把某域工具的 schema 移出 prompt。用户换域追问时，模型看得见的工具里
没有能回答的那个，于是答「当前不支持该类问题」——它没撒谎，但用户无法区分「没做」
与「不支持」。这在执行层永远不报错（``ToolExecutor`` 仍按全量校验），所以要靠判据钉住。

四条不可退让的性质：
1. **只在可疑时重问**：无 missing_params 的追问 + 本轮确实预筛过，才花第二次调用；
2. **重问必须真的带全量**：第二次的 system prompt 里要能看见被筛掉的工具；
3. **采用规则**：拿到动作或具体缺参才覆盖首次结论，否则保留首次措辞；
4. **取消要上抛**：``LLMAborted`` 不得在本模块被吞掉（否则用户点了停止还在烧 token）。
"""

import pytest

from app.services.ai_recognizer import agent_decision, agent_loop

EXECUTE_FUND_NAV = '{"action":"execute_tool","tool_name":"get_fund_nav","tool_params":{"symbol":"000001"}}'
EXECUTE_TEMPERATURE = '{"action":"execute_tool","tool_name":"get_market_temperature","tool_params":{}}'
EXECUTE_UNKNOWN_INDEX = (
    '{"action":"execute_tool","tool_name":"get_index_valuation","tool_params":{"question":"光伏估值"}}'
)
CLARIFY_UNSUPPORTED = '{"action":"ask_clarification","content":"当前不支持该类问题。"}'
CLARIFY_NEEDS_SYMBOL = '{"action":"ask_clarification","content":"请提供基金代码","missing_params":["symbol"]}'


class FakeCall:
    """按剧本返回 raw，并记录每次调用的 system_prompt / content / kwargs。"""

    def __init__(self, raws):
        self.raws = list(raws)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if not self.raws:
            raise AssertionError('剧本已用完，说明发生了预期外的额外调用')
        item = self.raws.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def fake_prompt_for(prefix='SYS'):
    """按 user_input 是否为空区分「预筛后」与「全量」两个 prompt。"""

    def prompt_for(user_input=''):
        return f'{prefix}:{"FULL" if not user_input else "NARROW"}'

    return prompt_for


def test_plain_execute_calls_model_once():
    """正常执行不应触发重问——这类轮次占绝大多数，多一次调用就是纯亏损。"""
    call = FakeCall([EXECUTE_FUND_NAV])

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), '那它和市场比呢', 'prompt', should_abort=None, model='m'
    )

    assert action['tool_name'] == 'get_fund_nav'
    assert len(call.calls) == 1
    assert call.calls[0]['system_prompt'] == 'SYS:NARROW'


def test_unsupported_clarification_retries_with_full_catalog():
    """域命中 + 无缺参追问 → 带全量清单重问，并采用重问拿到的动作。"""
    call = FakeCall([CLARIFY_UNSUPPORTED, EXECUTE_FUND_NAV])

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), '那它和市场比呢', 'prompt', should_abort=None, model='m'
    )

    assert len(call.calls) == 2, '预筛失控必须重问一次'
    assert call.calls[0]['system_prompt'] == 'SYS:NARROW'
    assert call.calls[1]['system_prompt'] == 'SYS:FULL', '重问必须换成全量清单'
    assert action['action'] == 'execute_tool'
    assert action['tool_name'] == 'get_fund_nav'


def test_clarification_with_missing_params_is_not_retried():
    """模型已找对工具、只缺参数 → 重问没有意义，直接去问用户。"""
    call = FakeCall([CLARIFY_NEEDS_SYMBOL])

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), '这只基金重仓什么', 'prompt', should_abort=None, model='m'
    )

    assert len(call.calls) == 1
    assert action['missing_params'] == ['symbol']


def test_full_catalog_turn_is_not_retried():
    """本轮本来就是全量清单（无域命中）→ 不存在「没看见」，重问纯浪费。"""
    call = FakeCall([CLARIFY_UNSUPPORTED])

    action, _ = agent_decision.run_turn(call, fake_prompt_for(), '你好', 'prompt', should_abort=None, model='m')

    assert len(call.calls) == 1
    assert action['action'] == 'ask_clarification'


def test_retry_prefers_missing_params_over_plain_refusal():
    """重问后模型改成「请提供代码」→ 这是更有信息的结论，必须采用。"""
    call = FakeCall([CLARIFY_UNSUPPORTED, CLARIFY_NEEDS_SYMBOL])

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), '那它和市场比呢', 'prompt', should_abort=None, model='m'
    )

    assert action['missing_params'] == ['symbol']
    assert action['content'] == '请提供基金代码'


def test_retry_keeps_first_wording_when_still_unsupported():
    """重问仍是无参追问 = 确实答不了，保留首次措辞（通常更贴用户提问）。"""
    call = FakeCall([CLARIFY_UNSUPPORTED, '{"action":"ask_clarification","content":"无法回答。"}'])

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), '那它和市场比呢', 'prompt', should_abort=None, model='m'
    )

    assert action['content'] == '当前不支持该类问题。'


def test_unknown_tool_retries_with_full_catalog():
    """域命中（本例因句尾提及 ETF 只命中 etf 域）+ 模型编了不存在的工具名 → 带全量重问。

    复现 2026-12-19 真机：用户追问里带 ETF，指数工具被预筛移出清单，模型先编
    get_index_valuation、重试再编 wind_index_valuation，白名单拒绝两次后整轮 error。
    """
    call = FakeCall([EXECUTE_UNKNOWN_INDEX, EXECUTE_FUND_NAV])
    question = '光伏行业指数不对，ETF 也不对'

    action, _ = agent_decision.run_turn(call, fake_prompt_for(), question, 'prompt', should_abort=None, model='m')

    assert len(call.calls) == 2, '编造工具名必须带全量清单重问一次'
    assert call.calls[0]['system_prompt'] == 'SYS:NARROW'
    assert call.calls[1]['system_prompt'] == 'SYS:FULL', '重问必须换成全量清单'
    assert action['action'] == 'execute_tool'
    assert action['tool_name'] == 'get_fund_nav'


def test_unknown_tool_on_full_catalog_is_not_retried():
    """本轮本来就是全量清单（无域命中）→ 再重问也是同一份清单，纯浪费。"""
    call = FakeCall([EXECUTE_UNKNOWN_INDEX])

    action, _ = agent_decision.run_turn(call, fake_prompt_for(), '你好', 'prompt', should_abort=None, model='m')

    assert len(call.calls) == 1
    assert action['tool_name'] == 'get_index_valuation'


def test_unknown_tool_in_plan_also_retries():
    """plan 里任一步工具名不在注册表都算未知工具（不只检查首步）。"""
    call = FakeCall(
        [
            '{"action":"execute_tool","plan":['
            '{"tool":"get_market_temperature","tool_params":{}},'
            '{"tool":"wind_index_valuation","tool_params":{}}]}',
            EXECUTE_TEMPERATURE,
        ]
    )

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), 'ETF 不对，那它和市场比呢', 'prompt', should_abort=None, model='m'
    )

    assert len(call.calls) == 2
    assert call.calls[1]['system_prompt'] == 'SYS:FULL'
    assert action['tool_name'] == 'get_market_temperature'


def test_prefer_clarification_when_first_tool_was_unknown():
    """首次是编造工具、重问改成追问 → 采用追问，别把不存在的工具名继续往下送。"""
    call = FakeCall([EXECUTE_UNKNOWN_INDEX, CLARIFY_NEEDS_SYMBOL])

    action, _ = agent_decision.run_turn(
        call, fake_prompt_for(), 'ETF 不对，那它和市场比呢', 'prompt', should_abort=None, model='m'
    )

    assert action['action'] == 'ask_clarification'
    assert action['missing_params'] == ['symbol']


def test_repeat_question_does_not_escalate():
    """重复提问时模型是在承接上文：全量清单也变不出新数据，重问只会换成重复调用。"""
    call = FakeCall([CLARIFY_UNSUPPORTED])

    action, _ = agent_decision.run_turn(
        call,
        fake_prompt_for(),
        '最近市场有什么机会吗？',
        'prompt',
        should_abort=None,
        model='m',
        history=[{'user': '最近市场有什么机会吗？', 'assistant': '综合温度 24.5，偏低。'}],
    )

    assert len(call.calls) == 1, '重复提问不该再花一次全量清单调用'
    assert action['action'] == 'ask_clarification'


def test_repeat_detection_only_covers_the_recent_window():
    """窗口外的同一问句不算重复：上文已不在 prompt 里，按新问题处理才符合模型所见。"""
    call = FakeCall([CLARIFY_UNSUPPORTED, EXECUTE_TEMPERATURE])

    action, _ = agent_decision.run_turn(
        call,
        fake_prompt_for(),
        '最近市场有什么机会吗？',
        'prompt',
        should_abort=None,
        model='m',
        history=[
            {'user': '最近市场有什么机会吗？', 'assistant': '综合温度 24.5，偏低。'},
            {'user': '023887 收益怎么样', 'assistant': '近一年跌 36.23%。'},
            {'user': '继续', 'assistant': '综合温度 24.5，偏低。'},
        ],
    )

    assert len(call.calls) == 2
    assert action['action'] == 'execute_tool'


def test_cancellation_propagates_instead_of_swallowed():
    """取消必须上抛：吞掉它会变成「用户点了停止，循环继续发请求」。"""
    from app.services.ai_recognizer.llm_retry import LLMAborted

    call = FakeCall([LLMAborted('cancelled')])

    with pytest.raises(LLMAborted):
        agent_decision.run_turn(call, fake_prompt_for(), '那它和市场比呢', 'prompt', should_abort=None, model='m')


def test_escalation_case_really_hides_the_tool():
    """钉住触发场景本身：这个提问的预筛清单里**确实看不见**基金工具。

    否则域线索一改，上面几条重问用例就会变成「重问了一个本来就看得见的清单」，
    全部恒真。判据取真实 ``_decision_system_prompt``，不构造假 prompt。

    注意不能直接 ``'get_fund_nav' in prompt`` 判定：``PLAN_INSTRUCTION`` 的多步示例里
    本身就是 ``{"tool":"get_fund_nav",…}``，全文包含会恒真。清单是「一行一工具」，
    故按行首 ``\\nget_fund_nav(`` 判定。
    """
    narrow = agent_loop._decision_system_prompt('那它和市场比呢')
    full = agent_loop._decision_system_prompt('')

    assert '\nget_market_temperature(' in narrow
    assert '\nget_fund_nav(' not in narrow, '预筛没筛掉基金工具，二次注入的触发场景已失效'
    assert '\nget_fund_nav(' in full
