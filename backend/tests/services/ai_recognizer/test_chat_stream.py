# -*- coding: utf-8 -*-
"""块级 SSE 编排层单测（D144）。

不触网、不碰真库：``chat_stream`` 的三个外部依赖（DB 会话 / 会话存取 / 一轮编排）
全换成桩，只钉**编排语义**——这四件事最容易碎，且都在「流已经开始了」的语境下：

1. **事件顺序**：``meta`` → ``block``\\* → ``turn``。``turn`` 是权威结果（含行级
   表格块），必须**最后**到；顺序错了前端会把中间态当答案。
2. **心跳**：模型还在想的时候按间隔发一条 SSE **注释帧**（``: keepalive``）。
   Nginx 缓冲关掉后静默连接会被中间代理按空闲超时掐断，心跳是保活手段；
   它不是事件、不带 event 名，客户端按 SSE 规范必须忽略。
3. **异常**：``SBException`` → ``error`` 事件（带错误码）；未预期异常 → 固定文案
   （绝不把异常细节泄给客户端，与 ``guard_error_envelope`` 同一纪律）。
4. **取消**：客户端断开（生成器被关闭）→ 置位取消，让服务端尽早收尾；
   **正常跑完不置位**——那会留下一条无主的取消标志。

「什么时候取消」这条最容易写反：``finished`` 标志区分「跑完了」与「中途夭折」，
判据钉在下面 ``test_normal_completion_does_not_request_cancel``。
"""

import json
import threading
from contextlib import contextmanager

import pytest

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import cancellation, chat_stream


# ── 桩 ──────────────────────────────────────────────────────────────────────
class _FakeSessionRow:
    """会话行的替身（只需 session_id）。"""

    session_id = 'sess-stream-1'


class _FakeDb:
    """DB 会话替身（工作线程里只调 commit）。"""

    def __init__(self):
        self.committed = 0

    def commit(self):
        self.committed += 1


class _FakeDatabase:
    """``chat_stream.database`` 的替身（非请求上下文 → 独立会话 → 自行提交）。"""

    def __init__(self):
        self.db = _FakeDb()

    @contextmanager
    def user_session(self):
        yield self.db


class _FakeSessionStore:
    """``chat_stream.session_store`` 的替身。"""

    def __init__(self):
        self.calls = []

    def load_or_create(self, db, *, session_id, user_id, goal, first_message):
        self.calls.append(
            {
                'session_id': session_id,
                'user_id': user_id,
                'goal': goal,
                'first_message': first_message,
            }
        )
        return _FakeSessionRow()


def _parse(raw: str):
    """SSE 帧文本流 → ``[(event, data)]``；注释帧记作 ``('keepalive', None)``。"""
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


@pytest.fixture
def stream_env(monkeypatch):
    """把三个外部依赖换成桩，并返回 ``(calls, release_gate)``。

    ``release_gate`` 用来把工作线程**卡住**：测「客户端断开」时必须让那一轮
    还没跑完（否则 ``finished`` 已置位，取消根本不会触发）。夹具退出时统一
    放行，免得工作线程白等超时。
    """
    calls = {'blocks': [], 'committed': 0}
    gate = threading.Event()
    store = _FakeSessionStore()
    fake_db = _FakeDatabase()

    def fake_run_agent(*, user_input, session, server_ctx, turn_id, thinking_mode, on_block, checkpoint=None):
        calls['input'] = user_input
        calls['server_ctx'] = server_ctx
        calls['turn_id'] = turn_id
        calls['thinking_mode'] = thinking_mode
        # 进入 agent 时还没提交过：写点由 run_agent 打点（此刻提交会白拿一次写锁）
        calls['committed_before_agent'] = fake_db.db.committed
        for block in calls['blocks']:
            on_block(block)
        if checkpoint is not None:
            checkpoint()  # 模拟 run_agent 的写点（真实实现在首个必须落库的写之后调它）
            calls['checkpoint_calls'] = calls.get('checkpoint_calls', 0) + 1
        # 卡住：让「客户端断开」这条路径有机会在跑完之前触发
        gate.wait(timeout=2)
        return {'type': 'result', 'content': '正文', 'session_id': session.session_id}

    monkeypatch.setattr(chat_stream, 'database', fake_db)
    monkeypatch.setattr(chat_stream, 'session_store', store)
    monkeypatch.setattr(chat_stream, 'run_agent', fake_run_agent)
    monkeypatch.setattr(chat_stream, 'KEEPALIVE_SECONDS', 0.05)
    calls['store'] = store
    calls['db'] = fake_db.db
    calls['gate'] = gate
    yield calls
    gate.set()  # 放行还卡着的工作线程（守护线程，但别让它白等）


def _run(**kwargs):
    """跑一轮流式对话，返回 ``(raw_text, events)``。"""
    params = {
        'user_id': 1,
        'user_input': '我的资产总览',
        'session_id': None,
        'goal': None,
        'turn_id': 'turn-1',
        'thinking_mode': 'auto',
        'family_id': 1,
        'visible_ledger_ids': [1, 2],
    }
    params.update(kwargs)
    raw = ''.join(chat_stream.stream_chat_turn(**params))
    return raw, _parse(raw)


# ── 帧格式 ──────────────────────────────────────────────────────────────────
def test_encode_sse_frame_format():
    frame = chat_stream.encode_sse({'event': 'meta', 'data': {'session_id': 's1'}})
    assert frame == 'event: meta\ndata: {"session_id": "s1"}\n\n'


def test_encode_sse_keeps_chinese_readable():
    """中文直出（转义成 \\uXXXX 只让体积翻倍，浏览器端不受益）。"""
    frame = chat_stream.encode_sse({'event': 'block', 'data': {'text': '结论'}})
    assert '结论' in frame
    assert '\\u' not in frame


def test_encode_keepalive_is_comment_frame():
    """心跳是 SSE 注释帧（以 ``:`` 开头）——不是事件，客户端按规范忽略。"""
    assert chat_stream.encode_keepalive() == ': keepalive\n\n'


# ── 事件顺序 ────────────────────────────────────────────────────────────────
def test_event_order_meta_blocks_turn(stream_env):
    stream_env['blocks'] = [
        {'type': 'summary', 'text': '结论'},
        {'type': 'text', 'text': '明细'},
    ]
    stream_env['gate'].set()
    raw, events = _run()
    assert [e[0] for e in events] == ['meta', 'block', 'block', 'turn']
    # meta 首帧：会话 id + agent 档模型名（#3759）。用量不在这里——它要等这一轮跑完
    # 才存在，故只随 turn 事件到（见 chat_stream 模块注释的事件协议表）。
    assert events[0][1] == {'session_id': 'sess-stream-1', 'model': chat_stream.meta_model()}
    assert events[1][1] == {'type': 'summary', 'text': '结论'}
    # turn 是权威结果：完整一轮信封
    assert events[-1][1]['type'] == 'result'
    assert events[-1][1]['content'] == '正文'


def test_turn_event_is_last_even_with_many_blocks(stream_env):
    """块再多，``turn`` 也在最后（前端以它为准覆盖中间态）。"""
    stream_env['blocks'] = [{'type': 'text', 'text': f'第{i}段'} for i in range(5)]
    stream_env['gate'].set()
    _raw, events = _run()
    assert [e[0] for e in events].count('turn') == 1
    assert events[-1][0] == 'turn'


def test_no_blocks_still_emits_meta_and_turn(stream_env):
    """非流式叙事（模型一次性给全文）也要有 meta 与 turn 两条终态事件。"""
    stream_env['gate'].set()
    _raw, events = _run()
    assert [e[0] for e in events] == ['meta', 'turn']


def test_worker_commits_its_own_transaction(stream_env):
    """工作线程在非请求上下文里开会话 → **自行提交**（请求级 teardown 管不到）。

    两次提交，都不是「攒到轮末」那一锤子买卖（2026-12-09 事务边界）：
    ① run_agent 的写点（checkpoint）——新会话 INSERT 一 flush 就拿着 SQLite 写锁
       （BEGIN IMMEDIATE），必须在这里让出，否则整轮模型调用期间都占着锁；
    ② 轮末（本轮原文回填 / trace / 记忆命中计数）。
    """
    stream_env['gate'].set()
    _run()
    assert stream_env['db'].committed == 2


def test_worker_hands_checkpoint_to_agent(stream_env):
    """提交动作必须真的**交给** run_agent 在写点执行——不交就等于锁握到轮末。"""
    stream_env['gate'].set()
    _run()
    assert stream_env['committed_before_agent'] == 0
    assert stream_env['checkpoint_calls'] == 1


def test_server_context_is_authoritative(stream_env):
    """服务端权威上下文透传（family_id / 可见账户集合 / user_id 由服务端给）。

    user_id（2026-12-16）：天天基金分析工具按调用者身份走自己的凭证/额度，
    必须随 server_ctx 下传；它不进工具 schema，模型无法伪造。
    """
    stream_env['gate'].set()
    _run(family_id=7, visible_ledger_ids=[3, 4])
    assert stream_env['server_ctx'] == {'family_id': 7, 'visible_ledger_ids': [3, 4], 'user_id': 1}


# ── 心跳 ────────────────────────────────────────────────────────────────────
def test_keepalive_emitted_while_model_thinks(stream_env):
    """模型还在想（工作线程未产出 turn）时按间隔发心跳注释帧。

    心跳夹在 ``meta`` 与 ``turn`` 之间——会话 id 先到（前端要拿它续接），
    之后模型还在想，于是先补一条保活帧。
    """
    _raw, events = _run()  # 工作线程被 gate 卡住 → 必然先出心跳
    kinds = [e[0] for e in events]
    assert kinds[0] == 'meta'
    assert 'keepalive' in kinds
    assert kinds.index('keepalive') < kinds.index('turn')
    # 心跳是注释帧：没有 event 名、不是一条消息
    keepalive = next(e for e in events if e[0] == 'keepalive')
    assert keepalive[1] is None


# ── 异常 ────────────────────────────────────────────────────────────────────
def test_sb_exception_becomes_error_event(monkeypatch, stream_env):
    def boom(**kwargs):
        raise SBException(ErrorCode.OCR_SERVICE_UNAVAILABLE.code, 'AI 服务暂时不可用', 503)

    monkeypatch.setattr(chat_stream, 'run_agent', boom)
    _raw, events = _run()
    assert events[-1][0] == 'error'
    assert events[-1][1]['message'] == 'AI 服务暂时不可用'
    assert events[-1][1]['error_code'] == ErrorCode.OCR_SERVICE_UNAVAILABLE.code


def test_error_path_commits_restored_session(monkeypatch, stream_env):
    """护栏拦截：checkpoint 已提交空 assistant 占位，异常路径也要提交还原。

    少这一锤子，agent_loop 里写回的原值只停在 ORM 内存，工作线程 close() 后
    数据库里仍是一条空回复轮次（2026-12-19 真机现象）。
    """

    def boom(**kwargs):
        kwargs['checkpoint']()  # 模拟 run_agent 的首个写点
        raise SBException(ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.code, '连续空转，请换一种问法', 429)

    monkeypatch.setattr(chat_stream, 'run_agent', boom)
    _raw, events = _run()
    assert events[-1][0] == 'error'
    assert events[-1][1]['error_code'] == ErrorCode.AGENT_TURN_LIMIT_EXCEEDED.code
    assert stream_env['db'].committed == 2  # 写点一次 + 还原一次


def test_unexpected_exception_becomes_generic_error(monkeypatch, stream_env):
    """未预期异常 → 固定文案（不泄细节）。"""

    def boom(**kwargs):
        raise RuntimeError('SELECT * FROM users WHERE password = ...')

    monkeypatch.setattr(chat_stream, 'run_agent', boom)
    raw, events = _run()
    assert events[-1][0] == 'error'
    assert events[-1][1]['message'] == ErrorCode.INTERNAL_ERROR.msg
    assert 'password' not in raw


# ── 取消 ────────────────────────────────────────────────────────────────────
def test_client_disconnect_requests_cancel(stream_env):
    """客户端断开（生成器被关闭）→ 置位取消，让服务端尽早收尾。"""
    gen = chat_stream.stream_chat_turn(
        user_id=1,
        user_input='你好',
        session_id=None,
        goal=None,
        turn_id='turn-cancel-1',
        thinking_mode='auto',
        family_id=1,
        visible_ledger_ids=[],
    )
    # 消费第一帧（meta），随后模拟客户端断开
    next(gen)
    gen.close()
    assert cancellation.is_cancelled('turn-cancel-1')
    cancellation.clear('turn-cancel-1')
    stream_env['gate'].set()


def test_thinking_block_becomes_thinking_event(stream_env):
    """思考块走**独立事件**（#3518）：老客户端按 event 分派、未知事件忽略。

    若把思考塞进 ``block`` 的一种 type，旧前端会把它当正文渲染——答案是错的。
    """
    stream_env['blocks'] = [
        {'type': 'thinking', 'text': '先看持仓。'},
        {'type': 'summary', 'text': '结论'},
    ]
    stream_env['gate'].set()
    _raw, events = _run()
    assert [e[0] for e in events] == ['meta', 'thinking', 'block', 'turn']
    assert events[1][1] == {'type': 'thinking', 'text': '先看持仓。'}


def test_normal_completion_does_not_request_cancel(stream_env):
    """正常跑完**不**置位取消（否则留下一条无主的取消标志）。"""
    stream_env['gate'].set()
    _run(turn_id='turn-done-1')
    assert not cancellation.is_cancelled('turn-done-1')


def test_error_turn_refunds_free_quota_exactly_once(stream_env, monkeypatch):
    """免费档轮次失败只退一次（_run_turn 的一次性保护）。"""
    calls = []
    monkeypatch.setattr(chat_stream.llm_free_quota, 'refund_free_quota', lambda uid, *a, **k: calls.append(uid))
    monkeypatch.setattr(
        chat_stream,
        'run_agent',
        lambda **kwargs: {'type': 'error', 'content': '上游失败', 'session_id': kwargs['session'].session_id},
    )
    stream_env['gate'].set()
    _run(free_consumed=True)
    assert calls == [1]
