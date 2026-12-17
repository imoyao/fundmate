# -*- coding: utf-8 -*-
"""见基行事（seefundgo）接入单测（2026-12-17，全部离线替身，不联网、不烧积分）。

守护四件事：
1. provider 是**会话式 + Bearer + question 强制注入**；
2. 能力白名单只含低额度单次工具，重工具（体检 submit/result、投顾域）显式排除；
3. 归属是 ``USER_PRIVATE``（用户自付费积分，不许退化成平台共享）；
4. 代码直调 service 的**缓存命中**与**失败降级**契约。
"""

import json

import pytest

from app.services.mcp.credentials import DataScope
from app.services.mcp.providers.seefundgo import (
    ATTRIBUTION_LINE,
    EXCLUDED_TOOLS,
    SeefundgoProvider,
)
from app.services.mcp.registry import get_provider, provider_names

# ── provider ────────────────────────────────────────────────

def test_registered_in_registry():
    assert 'seefundgo' in provider_names()
    assert isinstance(get_provider('seefundgo'), SeefundgoProvider)


def test_auth_headers_bearer_and_no_placeholder_for_empty_token():
    p = SeefundgoProvider()
    assert p.auth_headers('tok-xyz') == {'Authorization': 'Bearer tok-xyz'}
    # 空 token 不伪造占位值（响亮失败原则）
    assert p.auth_headers('') == {}


def test_protocol_is_streamable_http():
    assert SeefundgoProvider().protocol_version == '2025-06-18'
    assert 'fundfof.com' in SeefundgoProvider().base_url()


def test_wire_injects_question():
    """上游强制 question：调用方没给要用工具名兜底，给了则原样透传。"""
    p = SeefundgoProvider()
    body = p._wire('sfg_manager', {'name': '张三'})
    assert body['method'] == 'tools/call'
    args = body['params']['arguments']
    assert args['name'] == '张三'
    assert args['question'] == 'sfg_manager'  # 缺省兜底
    body2 = p._wire('sfg_manager', {'question': '这位经理怎么样'})
    assert body2['params']['arguments']['question'] == '这位经理怎么样'


def test_wire_does_not_mutate_caller_arguments():
    """缓存键依赖入参稳定：_wire 注入不得污染调用方 dict。"""
    original = {'name': '张三'}
    SeefundgoProvider()._wire('sfg_manager', original)
    assert original == {'name': '张三'}


def test_capability_whitelist_low_cost_only():
    p = SeefundgoProvider()
    assert p.tool_for('manager') == 'sfg_manager'
    assert p.tool_for('fof_underlying') == 'sfg_portfolio_fof_underlying'
    assert p.tool_for('style_attribution') == 'sfg_portfolio_style_attribution'
    assert p.tool_for('manager_opinion') == 'sfg_call_api'
    with pytest.raises(KeyError):
        p.tool_for('portfolio_check')  # 重工具不在白名单


def test_manager_opinion_fixed_args_lock_method_and_path():
    """观点能力经 call_api 兜底，method/path 锁死在 provider，调用方改不了。"""
    p = SeefundgoProvider()
    assert p.fixed_args_for('manager_opinion') == {
        'method': 'GET', 'path': '/api/fund-manager-page/opinion',
    }
    assert p.fixed_args_for('manager') == {}  # 普通能力无固定入参


def test_excluded_heavy_and_advisor_tools():
    """体检 submit/result 与投顾域必须显式排除，防止日后误接入。"""
    for tool in EXCLUDED_TOOLS:
        assert tool.startswith(('sfg_portfolio_check', 'sfg_portfolio_report', 'sfg_screen',
                                'sfg_rankings', 'sfg_similar', 'sfg_client_', 'sfg_advisor_'))
    assert 'sfg_portfolio_check_submit' in EXCLUDED_TOOLS
    assert 'sfg_portfolio_check_result' in EXCLUDED_TOOLS


def test_scope_is_user_private():
    p = SeefundgoProvider()
    for cap in ('manager', 'fof_underlying', 'style_exposure', 'optimize_scenarios'):
        assert p.scope_of(cap) == DataScope.USER_PRIVATE


def test_attribution_line():
    assert 'fundfof.com' in ATTRIBUTION_LINE


# ── transport 端到端（会话 + Bearer + question 随调用到达上游）──────

class _Resp:
    def __init__(self, status_code=200, headers=None, payload=None, content=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._payload = payload
        self.content = content if content is not None else b''

    def json(self):
        return self._payload


def test_transport_handshake_and_bearer_and_question():
    p = SeefundgoProvider()
    calls = []

    def fake_post(payload, sid):
        calls.append((payload, sid))
        if payload['method'] == 'initialize':
            return _Resp(headers={'Mcp-Session-Id': 'sess-1'},
                         payload={'jsonrpc': '2.0', 'id': 1, 'result': {}})
        if payload['method'] == 'notifications/initialized':
            # transport 会从这一跳的响应头再取一次 sid（transport.py:248），
            # 替身必须回带，否则真实拿到的 sess-1 会被覆盖成 None。
            return _Resp(headers={'Mcp-Session-Id': 'sess-1'}, payload={})
        # tools/call
        return _Resp(headers={'content-type': 'application/json'}, payload={
            'jsonrpc': '2.0', 'id': 2,
            'result': {'content': [{'type': 'text', 'text': json.dumps({'ok': 1})}]},
        })

    transport = p.build_transport(fake_post)
    text = transport.call_tool('sfg_manager', {'name': '张三'}, token='tok-xyz')

    assert json.loads(text) == {'ok': 1}
    methods = [c[0]['method'] for c in calls]
    assert methods == ['initialize', 'notifications/initialized', 'tools/call']
    # tools/call 回带会话 id
    assert calls[2][1] == 'sess-1'
    # question 注入到了上游 arguments
    assert calls[2][0]['params']['arguments']['question'] == 'sfg_manager'


def test_transport_session_reuse_no_rehandshake():
    """同一实例连续两次调用只握手一次（省一次往返，与既有 transport 契约一致）。"""
    p = SeefundgoProvider()
    calls = []

    def fake_post(payload, sid):
        calls.append(payload['method'])
        if payload['method'] == 'initialize':
            return _Resp(headers={'Mcp-Session-Id': 'sess-1'}, payload={'result': {}})
        if payload['method'] == 'notifications/initialized':
            return _Resp(payload={})
        return _Resp(headers={'content-type': 'application/json'}, payload={
            'result': {'content': [{'type': 'text', 'text': '{}'}]},
        })

    transport = p.build_transport(fake_post)
    transport.call_tool('sfg_manager', {}, token='tok')
    transport.call_tool('sfg_manager', {}, token='tok')
    assert calls.count('initialize') == 1


# ── 代码直调 service：缓存命中与降级 ────────────────────────

def test_service_cache_hit_avoids_second_upstream_call(monkeypatch):
    """同参数第二次调用命中缓存，不再打上游（省积分的核心承诺）。"""
    from app.services import seefundgo_service as svc

    calls = []

    class FakeTransport:
        def call_tool(self, tool, arguments, **kw):
            calls.append((tool, arguments))
            return json.dumps({'data': {'manager': '张三'}})

    monkeypatch.setattr(svc, '_transport', lambda uid: (FakeTransport(), 'tok'))
    svc.invalidate_cache('manager', {'name': '张三'})
    r1 = svc.call('manager', {'name': '张三'}, user_id='u1')
    r2 = svc.call('manager', {'name': '张三'}, user_id='u1')

    assert r1['ok'] is True and r1['cached'] is False
    assert r2['ok'] is True and r2['cached'] is True
    assert len(calls) == 1
    assert r1['attribution'] == ATTRIBUTION_LINE
    svc.invalidate_cache('manager', {'name': '张三'})


def test_service_unknown_capability_degrades_without_upstream(monkeypatch):
    from app.services import seefundgo_service as svc

    def should_not_call(*a, **k):
        raise AssertionError('未知能力不该打到上游')

    monkeypatch.setattr(svc, '_transport', should_not_call)
    r = svc.call('portfolio_check_submit', {}, user_id='u1')
    assert r['ok'] is False
    assert '没有能力' in r['error']


def test_service_failure_degrades_without_raising(monkeypatch):
    """MCP 错误转 ok=False 信封，不把异常抛给调用方（外部源降级契约）。"""
    from app.services import seefundgo_service as svc
    from app.services.mcp.errors import McpUnavailable

    class FailingTransport:
        def call_tool(self, tool, arguments, **kw):
            raise McpUnavailable('上游不可用', provider='seefundgo')

    monkeypatch.setattr(svc, '_transport', lambda uid: (FailingTransport(), 'tok'))
    svc.invalidate_cache('fof_underlying', {'codes': ['000001.OF']})
    r = svc.call('fof_underlying', {'codes': ['000001.OF']}, user_id='u1')
    assert r['ok'] is False
    assert r['data'] is None
    assert '上游' in r['error'] or '不可用' in r['error']
