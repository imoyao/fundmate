# -*- coding: utf-8 -*-
"""重新生成（#3760）：HTTP 层契约 + 存储契约落地.

钉住：

- `regenerate_id` 给出时按**该条消息的用户原话**重跑（message 可留空），旧回答进 `variants`；
- 信封带 `message_id`（前端重新生成 / 反馈的寻址键），且普通轮同样带；
- 只允许最后一条（中间那条 → 400，不动会话）；未知 id → 400；
- 重新生成会落**独立一行 trace**（token 独立计数：trace.tokens 是每轮一行）；
- 取消时原回答原样还回去（取消 = 该轮从未发生）；
- 流式端点同一契约（目标校验在流开始前 → 400）。
"""

import pytest

from app.domains.agent.models import AgentSession, AgentTrace
from app.services.ai_recognizer import guards as ai_guards
from app.services.ai_recognizer import llm as llm_module
from app.services.ai_recognizer import turn_messages


@pytest.fixture(autouse=True)
def _reset_agent_guards(monkeypatch):
    monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()
    yield
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()


def _fake_llm(reply='新答案'):
    """决策轮走 clarify（零工具，最省），叙事轮不会发生——够钉契约."""

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return '{"action":"ask_clarification","missing_params":[],"content":"' + reply + '"}'
        return reply

    return fake


def _seed(db, session_id, messages, **kw):
    db.add(AgentSession(session_id=session_id, user_id=1, messages=messages, **kw))
    db.commit()


def test_chat_envelope_carries_message_id(client, monkeypatch, db):
    """普通轮也要带 message_id——它是「重新生成 / 反馈」的寻址键."""
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm('先问一句'))
    resp = client.post('/api/agent/chat/', json={'message': '我的资产多少'})
    data = resp.get_json()['data']
    assert data['type'] == 'clarify'
    assert data['message_id'] and len(data['message_id']) == 32
    row = db.query(AgentSession).filter_by(session_id=data['session_id']).first()
    assert row.messages[-1]['id'] == data['message_id']


def test_regenerate_reruns_same_question_and_archives_old_answer(client, monkeypatch, db):
    mid = turn_messages.new_id()
    _seed(
        db,
        'sess-regen-1',
        [{'id': mid, 'user': '我的资产多少', 'assistant': '旧答案'}],
        turn_count=1,
    )
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm('新答案'))

    # message 留空：服务端取原提问
    resp = client.post('/api/agent/chat/', json={'session_id': 'sess-regen-1', 'regenerate_id': mid})
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['type'] == 'clarify' and data['content'] == '新答案'
    assert data['message_id'] == mid  # 同一轮次沿用原 id

    row = db.query(AgentSession).filter_by(session_id='sess-regen-1').first()
    assert len(row.messages) == 1  # 没有多出一条轮次
    assert row.messages[0]['user'] == '我的资产多少'  # 原提问不变
    assert row.messages[0]['assistant'] == '新答案'
    assert row.messages[0]['variants'] == ['旧答案']  # 旧回答保留为历史分支
    # trace 独立一行（token 独立计数口径 = 每轮一行）
    traces = db.query(AgentTrace).filter_by(session_id='sess-regen-1').order_by(AgentTrace.id).all()
    assert len(traces) == 1


def test_regenerate_twice_keeps_ordered_variants(client, monkeypatch, db):
    mid = turn_messages.new_id()
    _seed(db, 'sess-regen-2', [{'id': mid, 'user': 'q', 'assistant': '答一'}], turn_count=1)
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm('答二'))
    client.post('/api/agent/chat/', json={'session_id': 'sess-regen-2', 'regenerate_id': mid})
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm('答三'))
    client.post('/api/agent/chat/', json={'session_id': 'sess-regen-2', 'regenerate_id': mid})
    row = db.query(AgentSession).filter_by(session_id='sess-regen-2').first()
    assert row.messages[0]['assistant'] == '答三'
    assert row.messages[0]['variants'] == ['答一', '答二']  # 最旧在前
    assert len(row.messages) == 1


def test_regenerate_middle_message_400_without_side_effects(client, monkeypatch, db):
    first, second = turn_messages.new_id(), turn_messages.new_id()
    _seed(
        db,
        'sess-regen-3',
        [
            {'id': first, 'user': 'q1', 'assistant': 'a1'},
            {'id': second, 'user': 'q2', 'assistant': 'a2'},
        ],
        turn_count=2,
    )
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm())
    resp = client.post('/api/agent/chat/', json={'session_id': 'sess-regen-3', 'regenerate_id': first})
    assert resp.status_code == 400
    row = db.query(AgentSession).filter_by(session_id='sess-regen-3').first()
    assert [m['assistant'] for m in row.messages] == ['a1', 'a2']  # 会话一动未动


def test_regenerate_unknown_id_400(client, monkeypatch, db):
    _seed(db, 'sess-regen-4', [{'id': 'm1', 'user': 'q', 'assistant': 'a'}])
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm())
    resp = client.post('/api/agent/chat/', json={'session_id': 'sess-regen-4', 'regenerate_id': 'ghost'})
    assert resp.status_code == 400
    assert resp.get_json()['error_code'] == 1001


def test_regenerate_requires_session_id(client):
    resp = client.post('/api/agent/chat/', json={'message': '', 'regenerate_id': 'm1'})
    assert resp.status_code == 422


def test_regenerate_other_users_session_404(client, monkeypatch, db):
    mid = turn_messages.new_id()
    db.add(AgentSession(session_id='sess-regen-others', user_id=999, messages=[{'id': mid, 'user': 'q'}]))
    db.commit()
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm())
    resp = client.post('/api/agent/chat/', json={'session_id': 'sess-regen-others', 'regenerate_id': mid})
    assert resp.status_code == 404


def test_regenerate_cancel_restores_previous_answer(client, monkeypatch, db):
    """取消 = 该轮从未发生：原回答（含已有 variants）必须原样还在."""
    from app.services.ai_recognizer import cancellation
    from app.services.ai_recognizer import tools as tools_mod

    mid = turn_messages.new_id()
    _seed(
        db,
        'sess-regen-5',
        [{'id': mid, 'user': 'q', 'assistant': '旧答', 'variants': ['更旧的答']}],
        turn_count=1,
    )

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        # 叙事轮里被取消（真实时序：用户在那 10~60s 里点的停止）
        cancellation.request_cancel('sess-regen-5')
        return '【结论】本不该落库的答案'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    monkeypatch.setattr(
        tools_mod.ToolExecutor,
        'run',
        staticmethod(lambda name, params, server_ctx=None: {'status': 'success', 'data': {}}),
    )
    resp = client.post('/api/agent/chat/', json={'session_id': 'sess-regen-5', 'regenerate_id': mid})
    assert resp.get_json()['data']['type'] == 'cancelled'

    row = db.query(AgentSession).filter_by(session_id='sess-regen-5').first()
    assert row.messages == [{'id': mid, 'user': 'q', 'assistant': '旧答', 'variants': ['更旧的答']}]
    assert row.turn_count == 1  # 取消轮不占轮次


def test_prompt_projection_excludes_ids_and_variants(client, monkeypatch, db):
    """进入决策 prompt 的最近原文只能是 {user, assistant}（id 烧 token、variants 会串版）."""
    mid = turn_messages.new_id()
    _seed(
        db,
        'sess-regen-6',
        [{'id': mid, 'user': '上一问', 'assistant': '旧答', 'variants': ['废弃答']}],
        turn_count=1,
    )
    prompts = []

    def fake(content, system_prompt, **kwargs):
        prompts.append(content[0]['text'])
        return '{"action":"ask_clarification","missing_params":[],"content":"x"}'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    client.post('/api/agent/chat/', json={'message': '新问题', 'session_id': 'sess-regen-6'})
    assert prompts
    assert '废弃答' not in prompts[0]
    assert mid not in prompts[0]
    assert '上一问' in prompts[0]


def test_stream_regenerate_same_contract(client, monkeypatch, db):
    """流式端点同契约：目标校验在流开始前（中间那条 → 400）。"""
    first, second = turn_messages.new_id(), turn_messages.new_id()
    _seed(
        db,
        'sess-regen-stream',
        [{'id': first, 'user': 'q1', 'assistant': 'a1'}, {'id': second, 'user': 'q2', 'assistant': 'a2'}],
        turn_count=2,
    )
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm())
    resp = client.post(
        '/api/agent/chat/stream/',
        json={'session_id': 'sess-regen-stream', 'regenerate_id': first},
    )
    assert resp.status_code == 400


def test_stream_regenerate_writes_variants(client, monkeypatch, db):
    mid = turn_messages.new_id()
    _seed(db, 'sess-regen-stream2', [{'id': mid, 'user': 'q', 'assistant': '旧答'}], turn_count=1)
    monkeypatch.setattr(llm_module, 'call_llm', _fake_llm('流式新答'))
    resp = client.post(
        '/api/agent/chat/stream/',
        json={'session_id': 'sess-regen-stream2', 'regenerate_id': mid},
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert '"message_id": "' + mid + '"' in body
    row = db.query(AgentSession).filter_by(session_id='sess-regen-stream2').first()
    assert row.messages[0]['assistant'] == '流式新答'
    assert row.messages[0]['variants'] == ['旧答']
