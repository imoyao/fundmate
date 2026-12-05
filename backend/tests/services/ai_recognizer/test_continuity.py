# -*- coding: utf-8 -*-
"""对话续接回归网（2026-12-03 会话 f58ace06 实测：重复提问被原样复述）。

两条判据：
1. 决策轮 system prompt 必须带续接判据（省略式补全 / 同题不重复同一调用 / 判断类问题
   只给客观读数），且排在工具清单之前；
2. 叙事轮 prompt 必须带上文块（承接用）并明写「不得复用上文数字」，没有上文时逐字不变。
"""

import json

from app.domains.agent.models import AgentSession
from app.services.ai_recognizer import agent_loop, continuity, narrative_runner
from app.services.ai_recognizer import llm as llm_mod

REPEAT_Q = '最近市场有什么机会吗？'


# ── 判据 1：决策轮续接判据 ────────────────────────────────────────────────
def test_decision_system_prompt_carries_continuity_rules():
    prompt = agent_loop._decision_system_prompt(REPEAT_Q)
    for needle in ('续接与去重判据', '省略式', '相同或等价', 'ask_clarification', '客观读数'):
        assert needle in prompt, f'决策轮缺续接判据要点：{needle}'
    assert prompt.index('续接与去重判据') < prompt.index('可用工具清单'), '续接判据须排在工具清单之前'


def test_continuity_rules_mention_the_real_failure_mode():
    """实测故障的两种形态都要写进判据，否则模型只会照着旧规则再跑一遍。"""
    assert '继续' in continuity.RULES and '最近对话原文' in continuity.RULES
    assert '不要重复上一轮用过的工具与参数' in continuity.RULES
    assert '没有行业、板块、资金流数据' in continuity.RULES


# ── 上文块：有界、可承接、无上文时为空 ────────────────────────────────────
def test_prior_turns_keeps_last_two_and_clips_both_sides():
    messages = [{'user': f'u{i}', 'assistant': f'a{i}'} for i in range(5)]
    turns = continuity.prior_turns(messages)
    assert [t['user'] for t in turns] == ['u3', 'u4']
    assert [t['assistant'] for t in turns] == ['a3', 'a4']

    clipped = continuity.prior_turns([{'user': '字' * 500, 'assistant': '答' * 500}])[0]
    assert len(clipped['user']) == continuity._THREAD_SIDE_CAP + 1, '超长单侧必须截断（含省略号）'
    assert clipped['user'].endswith('…') and clipped['assistant'].endswith('…')


def test_thread_block_is_empty_without_history():
    assert continuity.thread_block([]) == ''
    assert continuity.thread_block(None) == ''


def test_thread_block_names_itself_as_context_not_data_source():
    block = continuity.thread_block([{'user': REPEAT_Q, 'assistant': '综合温度 24.5，偏低。'}])
    assert '仅用于承接与指代' in block
    assert '不要复述其中的段落或数字' in block
    assert '本轮所有数字必须来自本轮工具数据' in block
    assert json.loads(block.rsplit('：', 1)[1].strip()) == [{'user': REPEAT_Q, 'assistant': '综合温度 24.5，偏低。'}]


def test_is_repeat_matches_exact_question_within_window():
    history = [
        {'user': REPEAT_Q, 'assistant': '综合温度 24.5，偏低。'},
        {'user': '继续', 'assistant': '综合温度 24.5，偏低。'},
    ]
    assert continuity.is_repeat(history, f'  {REPEAT_Q} ') is True, '首尾空白不影响「同一句话再问一遍」'
    assert continuity.is_repeat(history, '市场有什么机会') is False, '近义改写属语义判断，不在确定性判定里猜'
    assert continuity.is_repeat([], REPEAT_Q) is False


# ── 判据 2：叙事 prompt 接入上文 ──────────────────────────────────────────
def _narrative_prompt(thread=''):
    return narrative_runner.build_prompt(
        user_input=REPEAT_Q,
        tool_name='get_market_temperature',
        result={'data': {'composite_temperature': {'value': 24.5}}},
        data_json='{"composite_temperature": {"value": 24.5}}',
        thinking_param=None,
        thread=thread,
    )


def test_narrative_prompt_is_unchanged_without_thread():
    assert '上文' not in _narrative_prompt()


def test_narrative_prompt_places_thread_before_tool_data():
    block = continuity.thread_block([{'user': '023887 收益怎么样', 'assistant': '近一年跌 36%。'}])
    prompt = _narrative_prompt(block)
    assert '023887 收益怎么样' in prompt
    assert prompt.index('上文（仅用于承接与指代') < prompt.index('基于以下分析数据')


# ── 集成：真跑一轮，叙事真的拿到上文 ─────────────────────────────────────
def test_run_agent_passes_prior_turn_into_narrative(monkeypatch):
    captured = {}

    def fake_llm(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return json.dumps(
                {'action': 'execute_tool', 'tool_name': 'get_market_temperature', 'tool_params': {}},
                ensure_ascii=False,
            )
        captured['narrative'] = content[0]['text']
        return '【结论】与上一轮一致。\n【明细】暂无。\n【风险提示】暂无。'

    def fake_run(name, params, server_ctx=None):
        return {'status': 'success', 'data': {'composite_temperature': {'value': 24.5}}}

    monkeypatch.setattr(llm_mod, 'call_llm', fake_llm)
    monkeypatch.setattr(agent_loop.ToolExecutor, 'run', staticmethod(fake_run))
    monkeypatch.setattr(agent_loop, '_write_trace', lambda *a, **k: None)

    session = AgentSession(
        session_id='continuity-1',
        user_id=1,
        messages=[
            {'user': '023887 收益怎么样', 'assistant': '近一年跌 36%。'},
            {'user': REPEAT_Q, 'assistant': '综合温度 24.5，偏低。'},
        ],
    )
    out = agent_loop.run_agent(REPEAT_Q, session)

    assert out['type'] == 'result'
    narrative = captured['narrative']
    assert '023887 收益怎么样' in narrative, '上一轮提问没进叙事 prompt，等于没有续接'
    assert '综合温度 24.5，偏低。' in narrative
    assert '不要复述其中的段落或数字' in narrative
    assert narrative.index('上文') < narrative.index('基于以下分析数据')
