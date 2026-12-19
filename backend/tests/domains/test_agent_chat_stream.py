# -*- coding: utf-8 -*-
"""POST /api/agent/chat/stream/ HTTP 层契约测试（D144 块级 SSE）。

钉住三件事：

1. **响应头**是 SSE 的硬要求：``text/event-stream`` + ``Cache-Control: no-cache``
   + ``X-Accel-Buffering: no``。最后一条最要紧——不加它 Nginx 会缓冲响应，
   事件被攒成一批下发，「块级」就退化成「等全部写完才一次性出现」。
2. **事件序**：``meta`` → ``block``\\* → ``turn``，且 ``turn`` 是权威结果
   （含行级表格块）。前端以它为准覆盖中间态。
3. **流开始前就能失败的两类**：会话越权 / 不存在 → 404（与 ``/chat/`` 同口径），
   不能塞进流里报「会话不存在」——那时状态码已经改不了了。

LLM 与 DB 全部替身：不触网、不写真库（工作线程自己开会话，见 chat_stream 模块注释）。
"""

import json
import threading
from contextlib import contextmanager

import pytest

from app.core.exceptions import ErrorCode
from app.domains.agent.models import AgentSession
from app.services.ai_recognizer import chat_stream
from app.services.ai_recognizer import guards as ai_guards


@pytest.fixture(autouse=True)
def _reset_agent_guards(monkeypatch):
    """重置限流/熔断的模块级内存状态，避免用例间相互干扰（同 test_agent_chat.py）。"""
    monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()
    yield
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()


class _FakeSessionRow:
    session_id = 'sess-stream-http'


class _FakeDb:
    def commit(self):
        pass


@contextmanager
def _fake_user_session():
    """工作线程的 DB 会话替身（不写真库）。"""
    yield _FakeDb()


@pytest.fixture
def stream_stub(monkeypatch):
    """把工作线程的三个外部依赖换成桩，并返回收到的块列表。"""
    blocks = []
    gate = threading.Event()

    def fake_run_agent(*, user_input, session, server_ctx, turn_id, thinking_mode, on_block, checkpoint=None):
        for block in blocks:
            on_block(block)
        if checkpoint is not None:
            checkpoint()  # 真实实现在本轮首个写点调它（写锁边界，见 run_agent docstring）
        gate.wait(timeout=2)
        return {
            'type': 'result',
            'content': '您的净资产为 12,000 元。',
            'session_id': session.session_id,
            'data': {'total_assets_cny': 12000},
            'blocks': [{'type': 'summary', 'text': '净值小幅上涨'}],
        }

    monkeypatch.setattr(chat_stream, 'database', type('D', (), {'user_session': staticmethod(_fake_user_session)}))
    monkeypatch.setattr(
        chat_stream,
        'session_store',
        type('S', (), {'load_or_create': staticmethod(lambda *a, **k: _FakeSessionRow())}),
    )
    monkeypatch.setattr(chat_stream, 'run_agent', fake_run_agent)
    yield blocks
    gate.set()


def _events(raw: str):
    """响应体 → ``[(event, data)]``；注释帧记作 ``('keepalive', None)``。"""
    out = []
    for chunk in raw.split('\n\n'):
        if not chunk.strip():
            continue
        if chunk.startswith(':'):
            out.append(('keepalive', None))
            continue
        event = None
        data = None
        for line in chunk.split('\n'):
            if line.startswith('event: '):
                event = line[len('event: ') :]
            elif line.startswith('data: '):
                data = json.loads(line[len('data: ') :])
        out.append((event, data))
    return out


def _post_stream(client, **body):
    body.setdefault('message', '我的资产总览')
    return client.post('/api/agent/chat/stream/', json=body)


# ── 响应头 ──────────────────────────────────────────────────────────────────
def test_stream_response_headers(client, stream_stub):
    """SSE 三件套响应头齐备（X-Accel-Buffering 缺了流式就退化）。"""
    resp = _post_stream(client)
    assert resp.status_code == 200
    assert resp.headers['Content-Type'].startswith('text/event-stream')
    assert resp.headers['Cache-Control'] == 'no-cache'
    assert resp.headers['X-Accel-Buffering'] == 'no'


# ── 事件序 ──────────────────────────────────────────────────────────────────
def test_stream_emits_meta_block_turn(client, stream_stub):
    """事件序：meta → block* → turn；turn 带完整信封与行级块。"""
    stream_stub.append({'type': 'summary', 'text': '净值小幅上涨'})
    stream_stub.append({'type': 'text', 'text': '基金贡献主要收益'})
    resp = _post_stream(client)
    assert resp.status_code == 200
    events = _events(resp.get_data(as_text=True))
    kinds = [e[0] for e in events]
    assert kinds[0] == 'meta'
    assert kinds.count('block') == 2
    assert kinds[-1] == 'turn'
    # 首帧 meta：会话 id + agent 档模型名（#3759）；用量随 turn 事件到
    assert events[0][1] == {'session_id': 'sess-stream-http', 'model': chat_stream.meta_model()}
    assert events[1][1] == {'type': 'summary', 'text': '净值小幅上涨'}
    turn = events[-1][1]
    assert turn['type'] == 'result'
    assert turn['data'] == {'total_assets_cny': 12000}
    assert turn['blocks'][0]['type'] == 'summary'


def test_stream_without_blocks_still_has_meta_and_turn(client, stream_stub):
    """没有小节时也有 meta 与 turn 两条（前端据此知道这轮结束了）。"""
    resp = _post_stream(client)
    events = _events(resp.get_data(as_text=True))
    assert [e[0] for e in events] == ['meta', 'turn']


# ── 流开始前的失败 ──────────────────────────────────────────────────────────
def test_stream_unknown_session_404(client, stream_stub):
    """不存在的会话 → 404（流开始前，与 /chat/ 同口径）。"""
    resp = _post_stream(client, session_id='sess-never-existed')
    assert resp.status_code == 404
    assert resp.get_json()['error_code'] == ErrorCode.RESOURCE_NOT_FOUND.code


def test_stream_foreign_session_404(client, stream_stub, db):
    """越权会话 → 404，且不泄露存在性（同 /chat/ 的口径）。"""
    db.add(AgentSession(session_id='sess-stream-others', user_id=999))
    db.commit()
    resp = _post_stream(client, session_id='sess-stream-others')
    assert resp.status_code == 404
    assert resp.get_json()['error_code'] == ErrorCode.RESOURCE_NOT_FOUND.code


def test_stream_invalid_thinking_422(client, stream_stub):
    """非法思考档 → 422（请求 schema 层挡住，不进模型）。"""
    resp = _post_stream(client, thinking='turbo')
    assert resp.status_code == 422


# ── 与非流式端点同源 ────────────────────────────────────────────────────────
def test_stream_and_chat_share_request_contract(client, stream_stub, db):
    """两个端点同体：同一个请求体（session_id / turn_id / thinking）都接受。"""
    db.add(AgentSession(session_id='sess-shared', user_id=1))
    db.commit()
    resp = _post_stream(client, session_id='sess-shared', turn_id='turn-shared-1', thinking='fast')
    assert resp.status_code == 200
    events = _events(resp.get_data(as_text=True))
    assert events[-1][0] == 'turn'
