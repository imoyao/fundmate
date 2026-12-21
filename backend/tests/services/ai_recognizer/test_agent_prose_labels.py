# -*- coding: utf-8 -*-
"""叙事正文去内部标识（``agent_prose_labels``）回归网。

真机事故（2026-12-20 会话 58d779f5）：工具出参 key 被逐字段念给用户——
「全期年化收益率（采用 XIRR 计算）为 13.31%」。字段名是机器契约不能改名，
所以判据是「无论模型怎么写，进用户眼睛之前都不许有内部标识」。
"""

from app.services.ai_recognizer import agent_prose_labels, narrative_runner

#: 事故原文（逐字摘自 agent_session.messages，删掉了后面的数值以聚焦口径）
INCIDENT = '全期年化收益率（采用 XIRR 计算）为 13.31%。'


def test_incident_sentence_loses_identifier_and_redundant_paren():
    out = agent_prose_labels.humanize(INCIDENT)
    assert 'XIRR' not in out
    assert 'xirr' not in out
    assert '年化收益率' in out
    assert '（采用' not in out and '（按' not in out, f'冗余括注没清：{out}'
    assert out.startswith('全期年化收益率为 13.31%')


def test_every_term_is_humanized():
    for term, label in agent_prose_labels.PROSE_TERMS:
        out = agent_prose_labels.humanize(f'这个 {term} 是多少')
        assert term not in out, f'{term} 没被替换'
        assert label in out, f'{term} 没换成 {label}：{out}'


def test_longer_keys_win_over_prefixes():
    """``pnl_rate`` 不能被 ``pnl`` 截成「盈亏_rate」（顺序即正确性，见模块注释）。"""
    out = agent_prose_labels.humanize('pnl_rate=12% 而 pnl=-8 元')
    assert '盈亏率' in out and '盈亏' in out
    assert 'rate' not in out
    assert '_' not in out


def test_humanize_is_idempotent_and_type_safe():
    once = agent_prose_labels.humanize('net_invested 与 total_invested')
    assert agent_prose_labels.humanize(once) == once
    assert agent_prose_labels.humanize(None) is None
    assert agent_prose_labels.humanize('') == ''
    assert agent_prose_labels.humanize(123) == 123


def test_natural_chinese_is_untouched():
    text = '你的盈亏是 120 元，市值 3000 元，成本价 1.00 元。'
    assert agent_prose_labels.humanize(text) == text


def test_clarify_outlet_humanizes_inner_identifiers(monkeypatch):
    """追问出口同样过散文口径：复用 dev #3830 的 fallback_replies，不另起第二份话术。

    判据是「用户看到的追问正文里没有内部标识」，不是「某模块函数被调了」——后者
    改动实现就假绿。这里走真 ``run_agent``，模型给非空 content，出口必须人话化。
    """
    from app.domains.agent.models import AgentSession
    from app.services.ai_recognizer import agent_loop
    from app.services.ai_recognizer import llm as llm_mod

    def fake(content, system_prompt, **kwargs):
        return '{"action":"ask_clarification","content":"要按 XIRR 口径看吗？","missing_params":[]}'

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    out = agent_loop.run_agent('我的组合收益怎么样？', AgentSession(session_id='prose_clarify', user_id=1))
    assert out['type'] == 'clarify'
    assert 'XIRR' not in out['content']
    assert '年化收益率' in out['content']


def test_runner_humanizes_both_paths():
    """接线判据：非流式出口必须过 humanize（流式块在 ``_push`` 里同源）。"""
    calls = {'n': 0}

    def fake_llm(**kwargs):
        calls['n'] += 1
        return '【结论】XIRR 13.31%，net_invested 为 406692.75 元。\n【明细】无。\n【风险提示】暂无。'

    narrative = narrative_runner.run_narrative(
        fake_llm,
        user_input='我的组合收益怎么样？',
        tool_name='get_portfolio_performance',
        result={'data': {'xirr': 0.1331}},
        system_prompt='叙事',
        usage={},
        cancel_check=lambda: False,
    )
    assert calls['n'] == 1
    assert 'XIRR' not in narrative and 'net_invested' not in narrative
    assert '年化收益率' in narrative and '净投入本金' in narrative
