# -*- coding: utf-8 -*-
"""HTTP 层：同会话互斥 / 用户级在途上限返回 429（#3949 / CNB #1937）。"""

import pytest

from app.core.exceptions import ErrorCode
from app.services.ai_recognizer import agent_concurrency
from app.services.ai_recognizer import guards as ai_guards


@pytest.fixture(autouse=True)
def _reset_agent_guards(monkeypatch):
    monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()
    agent_concurrency.reset()
    yield
    agent_concurrency.reset()
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()


def test_same_session_rejected_on_chat_and_stream(client):
    lease = agent_concurrency.acquire(1, 'sess-busy')
    try:
        for url in ('/api/agent/chat/', '/api/agent/chat/stream/'):
            resp = client.post(url, json={'message': 'hi', 'session_id': 'sess-busy'})
            assert resp.status_code == 429
            payload = resp.get_json()
            assert payload['error_code'] == ErrorCode.RATE_LIMIT_EXCEEDED.code
            assert '当前会话正在回答中' in payload['message']
    finally:
        lease.release()


def test_user_inflight_limit_rejects_second_session(client, monkeypatch):
    monkeypatch.setenv('AGENT_MAX_CONCURRENT_TURNS', '1')
    lease = agent_concurrency.acquire(1, 'sess-one')
    try:
        resp = client.post('/api/agent/chat/stream/', json={'message': 'hi', 'session_id': 'sess-two'})
        assert resp.status_code == 429
        payload = resp.get_json()
        assert payload['error_code'] == ErrorCode.RATE_LIMIT_EXCEEDED.code
        assert '同时进行的对话过多' in payload['message']
    finally:
        lease.release()
