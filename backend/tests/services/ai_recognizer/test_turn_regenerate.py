# -*- coding: utf-8 -*-
"""重新生成（#3760）：摘目标 → 重跑 → 旧回答进历史分支；取消要把原回答还回去."""

import pytest

from app.core.exceptions import SBException
from app.domains.agent.models import AgentSession
from app.services.ai_recognizer import turn_messages, turn_regenerate
from app.services.ai_recognizer.safety import repeat_tracker


def _session(messages, **kw):
    return AgentSession(session_id='sess-regen', user_id=1, messages=messages, **kw)


def test_begin_detaches_last_turn_and_returns_plan():
    session = _session([{'id': 'm1', 'user': '问什么', 'assistant': '旧答'}])
    plan = turn_regenerate.begin(session, 'm1')
    assert plan.user_text == '问什么'
    assert plan.previous_answer == '旧答'
    assert plan.variants == []
    assert session.messages == []  # 摘下来后 run_agent 会按原话追加占位


def test_begin_rejects_non_last_and_unknown():
    session = _session([{'id': 'm1'}, {'id': 'm2', 'user': 'q', 'assistant': 'a'}])
    with pytest.raises(SBException):
        turn_regenerate.begin(session, 'm1')
    with pytest.raises(SBException):
        turn_regenerate.begin(session, 'never')
    assert len(session.messages) == 2  # 被拒时不能动到会话


def test_begin_refuses_when_variants_full():
    """历史分支有上限（单行 JSON 体积有界）：满了要求改问法."""
    msgs = [{'id': 'm1', 'user': 'q', 'assistant': 'a', 'variants': ['v'] * turn_messages.MAX_VARIANTS}]
    with pytest.raises(SBException) as exc:
        turn_regenerate.begin(_session(msgs), 'm1')
    assert '重新生成' in exc.value.message


def test_begin_resets_repeat_and_loop_counters():
    """重新生成是用户显式动作，不该被「同一问法连续第 N 次」拦成标准话术."""
    session = _session([{'id': 'm1', 'user': 'q', 'assistant': 'a'}], state={'loop': {'fp_n': 2}})
    repeat_tracker.record(session.session_id, 'q')
    turn_regenerate.begin(session, 'm1')
    try:
        assert repeat_tracker.count(session.session_id) == 0
        assert 'loop' not in session.state
    finally:
        repeat_tracker.reset(session.session_id)


def test_finish_keeps_id_and_archives_previous_answer():
    session = _session([])
    plan = turn_regenerate.RegeneratePlan('m1', 'q', '旧答', ['更旧的答'])
    session.messages = [{'id': turn_messages.new_id(), 'user': 'q', 'assistant': '新答'}]
    out = turn_regenerate.finish(session, plan, {'type': 'result', 'content': '新答'})
    last = session.messages[-1]
    assert last['id'] == 'm1'  # 同一轮次沿用原 id（重新生成不换寻址）
    assert last['assistant'] == '新答'
    assert last['variants'] == ['更旧的答', '旧答']  # 最旧在前，原回答接在后面
    assert out['message_id'] == 'm1'


def test_finish_skips_blank_previous_answer():
    """上一轮没有回答（占位空串）时不往 variants 里塞空串."""
    session = _session([])
    plan = turn_regenerate.RegeneratePlan('m1', 'q', '   ', [])
    session.messages = [{'id': 'x', 'user': 'q', 'assistant': '新答'}]
    turn_regenerate.finish(session, plan, {'type': 'result'})
    assert 'variants' not in session.messages[-1]


def test_finish_restores_original_turn_on_cancel():
    """取消 = 该轮从未发生：用户原本那条回答必须原样还回去（含已有 variants）."""
    session = _session([])
    plan = turn_regenerate.RegeneratePlan('m1', 'q', '旧答', ['更旧的答'])
    out = turn_regenerate.finish(session, plan, {'type': 'cancelled'})
    assert out['type'] == 'cancelled'
    assert session.messages == [{'id': 'm1', 'user': 'q', 'assistant': '旧答', 'variants': ['更旧的答']}]


def test_finish_is_noop_without_plan():
    session = _session([{'id': 'm1', 'user': 'q', 'assistant': 'a'}])
    out = {'type': 'result'}
    assert turn_regenerate.finish(session, None, out) is out
