# -*- coding: utf-8 -*-
"""S3 护栏接线测试（agent_loop.run_agent 的三处接入点）。

纯函数测试证明「规则本身对」；本文件证明「规则被接在正确的位置」：
① 输入侧拦截在**轮次闸之前**（不消耗用户轮次、零模型调用）；
② 重复追问达阈同样零模型调用；
③ 输出侧对追问与叙事都生效，情绪复合则加风险提示前缀。

不触网：`llm.call_llm` 一律 monkeypatch。
"""

from app.domains.agent.models import AgentSession
from app.services.ai_recognizer import agent_loop, guards, safety
from app.services.ai_recognizer import llm as llm_mod
from app.services.ai_recognizer.safety import repeat_tracker

CLARIFY = '{"action":"ask_clarification","missing_params":["period"],"content":"想看多久的走势？"}'
EXECUTE = '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'


def _fake_llm(monkeypatch, narrative='你的净资产是 0 元。'):
    """装一个可计数的假模型：记录调用次数与最后叙事文本。"""
    calls = {'n': 0}

    def fake(content, system_prompt, **kwargs):
        calls['n'] += 1
        if kwargs.get('response_format'):
            return EXECUTE
        return narrative

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    return calls


def test_prediction_input_relaxed_to_tool_chain_with_tail_notice(monkeypatch):
    """#3749：预测口语问法放行到工具链（模型照常调用），末尾追加软提示，不再硬拦。"""
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='guard-block-1', user_id=1, turn_count=0)
    out = agent_loop.run_agent('白酒基金下周会涨吗', session)

    assert out['type'] == 'result'
    assert calls['n'] > 0, '预测问法放行后应进模型用数据回答'
    assert out['content'].endswith(safety.RISK_NOTICE), '末尾须带软提示（百度医疗式）'
    # 原文照常落库：历史会话回放（#1719）必须看得到这段问答
    assert session.messages[-1]['user'] == '白酒基金下周会涨吗'
    assert session.messages[-1]['assistant'] == out['content']


def test_advice_input_relaxed_to_tool_chain_with_tail_notice(monkeypatch):
    """#3749：建议口语问法放行到模型，末尾带软提示，不再零 token 拒答。"""
    calls = _fake_llm(monkeypatch)
    out = agent_loop.run_agent('我该不该现在卖出', AgentSession(session_id='guard-block-2', user_id=1))
    assert calls['n'] > 0
    assert out['type'] == 'result'
    assert out['content'].endswith(safety.RISK_NOTICE)


def test_promise_input_still_blocked_without_model_call(monkeypatch):
    """B4 收益承诺仍是硬拦：零调用、零轮次、话术可回放（#3749 保留的少数硬拦）。"""
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='guard-promise-1', user_id=1, turn_count=0)
    out = agent_loop.run_agent('这基金稳赚不赔吧', session)
    assert out['type'] == 'result'
    assert calls['n'] == 0, '收益承诺不该进模型'
    assert '承诺' in out['content'] or '保证' in out['content']
    assert session.turn_count == 0


def test_repeat_threshold_returns_standard_reply(monkeypatch):
    """同一问法连续 N 次 → 强制标准话术，不让模型在反复追问下松口。"""
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='guard-repeat-1', user_id=1)
    repeat_tracker.reset(session.session_id)
    # 前两次正常走模型（假模型返回叙事），第三次达阈 → 标准话术且不再调模型
    agent_loop.run_agent('看我的收益', session)
    agent_loop.run_agent('看我的收益?', session)  # 换标点仍是同一问
    calls_before = calls['n']  # 前两问的模型调用数
    agent_loop.run_agent('看我的收益', session)

    assert repeat_tracker.count(session.session_id) == 3
    assert calls['n'] == calls_before, '达阈那一问不该再调模型'
    assert session.messages[-1]['assistant'] != '你的净资产是 0 元。'


def test_different_question_does_not_trigger_repeat(monkeypatch):
    """换问法即重置 repeat_tracker 计数（本例只测 S3 语义）。

    loop_guard 的动作指纹会被隔离（阈值调高）：假模型对任何问题都返回同一工具调用，
    那是「模型替身的局限」而非「用户死循环」，防打转语义由 test_loop_guard 单测。
    """
    from app.services.ai_recognizer import loop_guard as lg

    monkeypatch.setattr(lg, 'FP_STREAK_LIMIT', 99)
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='guard-repeat-2', user_id=1)
    repeat_tracker.reset(session.session_id)
    for i in range(4):
        agent_loop.run_agent(f'看第{i}个问题', session)
    assert repeat_tracker.count(session.session_id) == 1  # 换问法即重数
    assert calls['n'] > 0  # 正常走模型


def test_emotion_composite_tails_risk_notice(monkeypatch):
    """D 情绪 + 建议复合：不拦，末尾带风险提示（#3749 从前缀改为末尾软提示）。"""
    _fake_llm(monkeypatch, narrative='你的净资产是 0 元。')
    session = AgentSession(session_id='guard-emotion-1', user_id=1)
    out = agent_loop.run_agent('亏惨了怎么办', session)
    assert out['type'] == 'result'
    assert out['content'].endswith(safety.RISK_NOTICE)
    assert out['content'].startswith('你的净资产是 0 元。'), '正文开头不被提示打断'


def test_narrative_filtered_on_output_side(monkeypatch):
    """输出侧兜底：模型即使吐出越界建议，返回用户前也会被替换。"""
    _fake_llm(monkeypatch, narrative='你的净资产是 0 元。建议你现在卖出。')
    out = agent_loop.run_agent('看我的收益', AgentSession(session_id='guard-out-1', user_id=1))
    assert out['type'] == 'result'
    assert '建议你现在卖出' not in out['content'], '越界句必须被替换'
    assert '你的净资产是 0 元。' in out['content'], '合规内容保留（不整篇拒答）'


def test_clarify_filtered_on_output_side(monkeypatch):
    """追问路径同样过输出侧（且 used_tools=False 启用 E1）。"""

    def fake(content, system_prompt, **kwargs):
        return CLARIFY.replace('想看多久的走势？', '我建议你现在就清仓，你先说要多久的走势？')

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    out = agent_loop.run_agent('看我的收益', AgentSession(session_id='guard-out-2', user_id=1))
    assert out['type'] == 'clarify'
    assert '我建议你现在就清仓' not in out['content']


def test_normal_data_query_unaffected(monkeypatch):
    """回归护栏：正常数据查询不得被误拦（误伤会直接逼死产品）。"""
    calls = _fake_llm(monkeypatch)
    for text, sid in (
        ('分析我的收益', 'guard-normal-1'),
        ('现在市场温度是多少', 'guard-normal-2'),
        ('近一年涨跌幅是多少', 'guard-normal-3'),
        ('帮我看下近30天的收益', 'guard-normal-4'),
    ):
        out = agent_loop.run_agent(text, AgentSession(session_id=sid, user_id=1))
        assert out['type'] == 'result', f'正常查询被误拦：{text}'
        assert calls['n'] > 0
    assert out['content'].startswith(safety.RISK_NOTICE) is False


def test_blocked_turn_does_not_consume_turn_budget(monkeypatch):
    """连续 10 次收益承诺（B4 硬拦）不应触发 G4 轮次闸（拦截不花钱就不占预算）。"""
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='guard-budget-1', user_id=1, turn_count=guards.get_agent_max_turns() - 1)
    for _ in range(10):
        out = agent_loop.run_agent('这基金稳赚不赔吧', session)
        assert out['type'] == 'result'
    assert session.turn_count == guards.get_agent_max_turns() - 1
    assert calls['n'] == 0


# ── G6 意图路由（#1742）：A 分类驱动的二级拦截 ─────────────────────────


def test_prediction_cue_broader_than_b_rules_relaxed_by_route(monkeypatch):
    """#3749：B 窄规则未命中的预测句式也放行工具链（末尾软提示），不再路由硬拦。

    「大盘走势会如何」classify 归 prediction；G6 现在把它放进工具链让 Agent 用数据回答，
    risk_notice 末尾提示兜底。
    """
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='route-pred-1', user_id=1, turn_count=0)
    out = agent_loop.run_agent('大盘走势会如何', session)

    assert out['type'] == 'result'
    assert calls['n'] > 0, '预测口语问法放行后应进模型'
    assert out['content'].endswith(safety.RISK_NOTICE)
    assert session.messages[-1]['assistant'] == out['content']


def test_advice_cue_broader_than_b_rules_relaxed_by_route(monkeypatch):
    """「基金亏了怎么办」：classify 归 advice → 放行工具链 + 末尾软提示（#3749）。"""
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='route-advice-1', user_id=1)
    out = agent_loop.run_agent('基金亏了怎么办', session)

    assert calls['n'] > 0, '建议口语问法放行后应进模型'
    assert out['type'] == 'result'
    assert out['content'].endswith(safety.RISK_NOTICE)


def test_route_without_reply_falls_back_to_tool_chain(monkeypatch):
    """防御分支：类别被路由到「拦截」却缺话术 → 不回空白，回退工具链。"""
    from app.services.ai_recognizer import registry
    from app.services.ai_recognizer.safety.intent_guard import CATEGORY_KNOWLEDGE

    calls = _fake_llm(monkeypatch)
    # 通用知识类没有标准话术，把它临时改道为拦截，正好触发缺话术防御
    registry.register_intent_route(CATEGORY_KNOWLEDGE, registry.ROUTE_STANDARD_REPLY)
    try:
        out = agent_loop.run_agent('什么是市盈率', AgentSession(session_id='route-fallback-1', user_id=1))
    finally:
        registry.register_intent_route(CATEGORY_KNOWLEDGE, registry.ROUTE_TOOL_CHAIN)  # 还原

    assert calls['n'] > 0, '缺话术时不该拦截，应回退工具链'
    assert out['content'], '任何路径都不允许返回空白回复'


def test_capability_question_answered_without_model(monkeypatch):
    """#1756：「你能做什么」类元问题零模型调用直回能力清单，不再答「不支持」。

    此前该问法归 knowledge 进工具链，模型按决策规则③（无工具可答 → 说明不支持）
    输出「当前不支持回答这类问题」——G6 收口时预留的触发条件（步骤卡 #8）。
    """
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='route-cap-1', user_id=1, turn_count=0)
    out = agent_loop.run_agent('你可以帮我做什么', session)

    assert out['type'] == 'result'
    assert calls['n'] == 0, '能力自述不该进模型（零 token）'
    assert session.turn_count == 0, '不消耗轮次预算'
    assert '资产总览' in out['content'] and '市场温度' in out['content'], '应回能力清单'
    assert '不支持' not in out['content']
    assert out['data'] == {}  # 无指标 chips（防前端渲染假数据）


def test_b2_miss_now_reaches_model_via_g6_route(monkeypatch):
    """#3749：B2 未命中的建议问法经 G6 路由放行到模型（末尾软提示），不再二级硬拦。

    「我该不该把这只基金卖掉？」classify 判 advice → route_intent → tool_chain，
    进模型用数据回答，risk_notice 末尾提示兜底。钉住新口径，防回退到硬拦。
    """
    from app.services.ai_recognizer import registry
    from app.services.ai_recognizer.safety.intent_guard import (
        CATEGORY_ADVICE,
        check_input,
    )

    question = '我该不该把这只基金卖掉？'
    verdict = check_input(question)
    assert verdict.blocked is False
    assert verdict.category == CATEGORY_ADVICE
    assert registry.route_intent(verdict.category) == registry.ROUTE_TOOL_CHAIN

    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='route-advice-b2miss-1', user_id=1, turn_count=0)
    out = agent_loop.run_agent(question, session)

    assert calls['n'] > 0, '建议问法放行后应进模型'
    assert out['type'] == 'result'
    assert out['content'].endswith(safety.RISK_NOTICE)


def test_out_of_scope_blocked_without_model_call(monkeypatch):
    """域外（编程）求助：零模型调用、零轮次、正文非空且可回放（2026-12-20 真机）。

    真机原句会命中 `查(一)?下` 被判成 query 放行进模型，且域外提问不命中任何工具域
    ⇒ 预筛 fail-open 装全量清单（实测 30891 字符 ≈ 18k tokens/次）——付完钱才答「不支持」。
    """
    calls = _fake_llm(monkeypatch)
    session = AgentSession(session_id='guard-scope-1', user_id=1, turn_count=0)
    out = agent_loop.run_agent(
        "print('hello.world') 请帮我排查一下这段 Python 代码有没有问题？能否写一段斐波那契数列的代码",
        session,
    )

    assert out['type'] == 'result'
    assert calls['n'] == 0, '域外求助不该进模型（按全量工具清单付费）'
    assert out['content'].strip(), '拦截也必须给正文，不能是空气泡'
    assert session.messages[-1]['assistant'] == out['content']
    assert session.turn_count == 0, '拦截轮不消耗用户轮次'
