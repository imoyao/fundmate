# -*- coding: utf-8 -*-
"""单轮用量元数据（#3759）：turn 信封补 ``usage`` / ``model`` / ``latency_ms`` / ``session_tokens``。

四类出口都要带（result / clarify / error / cancelled）——只补 result 的话，用户
「问一句没查数（被追问）」那一轮就看不到花了多少 token，等于把成本最容易被忽略的
那一段藏起来。另钉三条边界：

1. **零模型调用的轮次不带**（输入侧护栏拦截）：那一轮没有用量可言，写个全 0 的
   字段会让前端多渲染一个假数字；
2. **会话累计按 agent_trace 求和**（含本轮），跨轮递增；
3. **拿不到 DB 时省略 session_tokens**（不写 0）——前端「无数据留空」的口径靠它。
"""

from app.domains.agent.models import AgentSession, AgentTrace
from app.services.ai_recognizer import agent_loop, turn_usage
from app.services.ai_recognizer import llm as llm_mod


def _fake(content, system_prompt, **kwargs):
    """决策轮 / 叙事轮共用的假件：每次调用往 usage_sink 累加 42 token + 10 命中缓存。"""
    sink = kwargs.get('usage_sink')
    if sink is not None:
        sink['tokens'] = sink.get('tokens', 0) + 42
        sink['cached'] = sink.get('cached', 0) + 10
    if kwargs.get('response_format'):
        return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
    return '【结论】x。\n【明细】y。\n【风险提示】暂无。'


def _attach(db, session_id):
    sess = AgentSession(session_id=session_id, user_id=1)
    db.add(sess)
    db.flush()
    return sess


def test_result_turn_carries_usage(db, monkeypatch):
    """result 态：本轮 usage = 决策 + 叙事两次调用之和；model / latency_ms 齐备。"""
    monkeypatch.setattr(llm_mod, 'call_llm', _fake)
    sess = _attach(db, 'usage_result')
    out = agent_loop.run_agent('分析我的收益', sess)

    assert out['type'] == 'result'
    assert out['usage'] == {'tokens': 84, 'cached': 20}
    assert out['model'] == llm_mod.ARK_MODEL_AGENT
    assert isinstance(out['latency_ms'], int) and out['latency_ms'] >= 0
    assert out['session_tokens'] == 84  # 本轮 trace 已落库，累计含本轮


def test_session_tokens_accumulate_across_turns(db, monkeypatch):
    """会话累计跨轮递增：第 2 轮 = 第 1 轮 + 本轮（按 agent_trace.tokens 求和）。"""
    monkeypatch.setattr(llm_mod, 'call_llm', _fake)
    sess = _attach(db, 'usage_multi')
    first = agent_loop.run_agent('分析我的收益', sess)
    second = agent_loop.run_agent('再看看持仓成本', sess)

    assert first['session_tokens'] == 84
    assert second['session_tokens'] == 168
    rows = db.query(AgentTrace).filter_by(session_id='usage_multi').all()
    assert sum(r.tokens for r in rows) == second['session_tokens']


def test_clarify_turn_carries_usage(db, monkeypatch):
    """clarify 态：只有决策轮一次调用，同样要带用量（最容易被漏掉的那一轮）。"""

    def fake(content, system_prompt, **kwargs):
        sink = kwargs.get('usage_sink')
        if sink is not None:
            sink['tokens'] = sink.get('tokens', 0) + 42
        return '{"action":"ask_clarification","missing_params":["period"],"content":"想分析多久？"}'

    monkeypatch.setattr(llm_mod, 'call_llm', fake)
    sess = _attach(db, 'usage_clarify')
    out = agent_loop.run_agent('帮我分析一下', sess)

    assert out['type'] == 'clarify'
    assert out['usage'] == {'tokens': 42, 'cached': 0}
    assert out['session_tokens'] == 42


def test_error_turn_carries_usage(db, monkeypatch):
    """error 态：两次决策调用（首败 + 重试）的 token 照样要能看见。"""
    monkeypatch.setattr(
        agent_loop.ToolExecutor, 'run', staticmethod(lambda *a, **k: {'status': 'error', 'msg': 'boom'})
    )
    monkeypatch.setattr(llm_mod, 'call_llm', _fake)
    sess = _attach(db, 'usage_error')
    out = agent_loop.run_agent('分析我的收益', sess)

    assert out['type'] == 'error'
    assert out['usage']['tokens'] == 84  # 两次决策各 42，无叙事轮
    assert out['session_tokens'] == 84


def test_cancelled_turn_carries_usage(db, monkeypatch):
    """cancelled 态：已花掉的 token 照样要能看见（取消不退钱）。"""
    from app.services.ai_recognizer import cancellation

    def fake_tool(name, params, server_ctx=None):
        cancellation.request_cancel('usage_cancel')
        return {'status': 'success', 'data': {'k': 1}}

    monkeypatch.setattr(agent_loop.ToolExecutor, 'run', staticmethod(fake_tool))
    monkeypatch.setattr(llm_mod, 'call_llm', _fake)
    sess = _attach(db, 'usage_cancel')
    out = agent_loop.run_agent('分析我的收益', sess)

    assert out['type'] == 'cancelled'
    assert out['usage']['tokens'] == 42  # 只有决策轮那一次
    assert out['latency_ms'] >= 0


def test_blocked_turn_has_no_usage(db, monkeypatch):
    """输入侧护栏拦截轮（零模型调用）**不带**用量字段——不能写个 0 糊弄。"""

    def fail_llm(*args, **kwargs):
        raise AssertionError('拦截轮不得调模型')

    monkeypatch.setattr(llm_mod, 'call_llm', fail_llm)
    sess = _attach(db, 'usage_blocked')
    out = agent_loop.run_agent('稳赚不赔吗', sess)

    assert out['type'] == 'result'
    for key in ('usage', 'model', 'latency_ms', 'session_tokens'):
        assert key not in out, f'零调用轮不该带 {key}'


def test_session_tokens_omitted_without_db(monkeypatch):
    """游离会话（没有 ORM 会话）→ 省略 session_tokens，不写 0。"""
    monkeypatch.setattr(llm_mod, 'call_llm', _fake)
    out = agent_loop.run_agent('分析我的收益', AgentSession(session_id='usage_offline', user_id=1))
    assert out['usage'] == {'tokens': 84, 'cached': 20}
    assert 'session_tokens' not in out


def test_session_tokens_sums_only_this_session(db):
    """累计只算本会话（同表其他 session 的 trace 不得混进来）。"""
    sess = _attach(db, 'usage_only_mine')
    db.add(AgentTrace(session_id='usage_only_mine', turn=1, tokens=60, intent='execute_tool', status='result'))
    db.add(AgentTrace(session_id='usage_other', turn=1, tokens=999, intent='execute_tool', status='result'))
    db.flush()
    assert turn_usage.session_tokens(sess) == 60
