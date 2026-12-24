# -*- coding: utf-8 -*-
"""天天基金只读分析工具桥判据（2026-12-16）。

红线优先：user_id 只认 server_ctx（模型伪造被剔除）、未接入只给授权引导、
绝不回退平台凭证/串用他人额度。
"""

import json

from app.services.ai_recognizer import tools, tools_connector
from app.services.ai_recognizer.tools import ToolExecutor
from app.services.connectors.errors import ConnectorAuthError

FIRST = next(iter(tools_connector.CONNECTOR_TOOLS))


def _fake_connector(calls, *, raise_auth=False):
    class Fake:
        def invoke_analysis(self, user_id, skill_id, fields):
            calls.append((user_id, skill_id, fields))
            if raise_auth:
                raise ConnectorAuthError('尚未连接天天基金，请先扫码登录')
            return {'success': True, 'data': {'ok': True}}

    return Fake()


def test_all_analysis_tools_registered_with_schema():
    names = set(tools_connector.CONNECTOR_TOOLS)
    registered = {m['name'] for m in tools.TOOLS_METADATA}
    assert names <= registered, f'未注册：{names - registered}'
    for name in names:
        meta = next(m for m in tools.TOOLS_METADATA if m['name'] == name)
        assert meta['parameters']['type'] == 'object'
        assert meta['parameters']['properties']


def test_user_id_only_from_server_ctx_forgery_stripped(monkeypatch):
    """模型塞 user_id=999 也无效：apply_server_context 剔除后只认服务端 42。"""
    calls = []
    monkeypatch.setattr(
        'app.services.connectors.registry.get_connector', lambda p: _fake_connector(calls), raising=False
    )
    spec = tools_connector.CONNECTOR_TOOLS[FIRST]
    fields = {k: 'x' for k in spec.required} or {k: 'x' for k in spec.one_of}
    out = ToolExecutor.run(FIRST, {**fields, 'user_id': 999}, server_ctx={'user_id': 42})
    assert out['status'] == 'success', out
    assert calls[0][0] == 42, '必须走服务端 user_id，不能用模型伪造的'


def test_no_user_id_never_falls_back_to_platform(monkeypatch):
    """没有服务端身份时直接拒绝，绝不拿平台凭证顶上。"""
    calls = []

    def fail_if_called(_p):
        raise AssertionError('无 user_id 时不应触达 connector')

    monkeypatch.setattr('app.services.connectors.registry.get_connector', fail_if_called, raising=False)
    spec = tools_connector.CONNECTOR_TOOLS[FIRST]
    fields = {k: 'x' for k in spec.required} or {k: 'x' for k in spec.one_of}
    out = ToolExecutor.run(FIRST, fields, server_ctx={})
    assert out['status'] == 'error'
    assert '登录' in out['msg'] or '用户身份' in out['msg']


def test_not_connected_returns_auth_guidance(monkeypatch):
    """未接入天天基金：返回授权引导（success 信封），不抛原始异常。"""
    monkeypatch.setattr(
        'app.services.connectors.registry.get_connector',
        lambda p: _fake_connector([], raise_auth=True),
        raising=False,
    )
    spec = tools_connector.CONNECTOR_TOOLS[FIRST]
    fields = {k: 'x' for k in spec.required} or {k: 'x' for k in spec.one_of}
    out = ToolExecutor.run(FIRST, fields, server_ctx={'user_id': 42})
    assert out['status'] == 'success', out
    data = json.loads(out['data'])
    assert data['success'] is False and '扫码' in data['guidance']


def test_one_of_required(monkeypatch):
    """契约「至少传一项」：两个实体参数都空时明确报错，不打上游。"""
    calls = []
    monkeypatch.setattr(
        'app.services.connectors.registry.get_connector', lambda p: _fake_connector(calls), raising=False
    )
    name = 'ttfund_fund_detail'  # fcode / fund_name 至少一项
    out = ToolExecutor.run(name, {}, server_ctx={'user_id': 42})
    assert out['status'] == 'error' and '至少' in out['msg']
    assert not calls
