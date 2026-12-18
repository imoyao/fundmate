# -*- coding: utf-8 -*-
"""ETF/指数数据工具桥判据（2026-12-18）。

红线：user_id 只认 server_ctx；未配置 / Key 失效给带服务名的连接引导（不是笼统
「未认证」）；能力目录必须标出「需连接哪张 ETF 卡」并归入外部数据分组。
"""

import json

from app.services.ai_recognizer import capability_catalog as cc
from app.services.ai_recognizer import tools
from app.services.ai_recognizer.tools import ToolExecutor
from app.services.etf_connectors.base import EtfConnectorAuthError
from app.services.mcp.errors import McpUserTokenMissing
from app.services.mcp.token_policy import card_name


def test_etf_tools_carry_provider_card_and_external_group():
    """8 个 ETF 工具都要标出需连接哪张卡、中文服务名、外部数据分组。"""
    caps = {c['key']: c for c in cc.build_capability_catalog()}
    # 可见性分层后，目录只含 public ETF 工具；htbr 经理（agent_only）、华宝元工具（internal）
    # 不进目录，其分层由 test_tool_visibility_layer 单独钉住。
    providers = {
        'efund_etf_screen': 'efund',
        'efund_stock_to_etf': 'efund',
        'etfirst_realtime': 'etfirst',
        'etfirst_market_heat': 'etfirst',
    }
    for key, provider in providers.items():
        cap = caps[key]
        assert cap['requires_connection'] == provider, key
        assert cap['connection_name'] == card_name(provider), key
        assert cap['provider_name'] == card_name(provider), key
        assert cap['group'] == cc.GROUP_EXTERNAL, key
        assert cap['connected'] is False, key
        assert '（ETF数据）' not in cap['label'], key


def test_etf_connected_state_uses_user_credentials(monkeypatch):
    """给了 user_id 才读连接态：连了 htbr，public 的 efund 工具仍显示未连接。

    htbr 经理工具已 agent_only 不进目录，故用 efund 工具验证「连接态按 provider 区分」。
    """
    from unittest import mock

    with mock.patch('app.services.mcp.user_credentials.connected_providers', return_value=frozenset({'htbr'})):
        caps = {c['key']: c for c in cc.build_capability_catalog(user_id=7)}
    assert caps['efund_etf_screen']['connected'] is False  # 只连了 htbr，efund 仍未连接
    assert caps['get_assets_overview']['connected'] is True


def test_missing_etf_credential_returns_named_guidance(monkeypatch):
    """未填 Key：返回带服务名的连接引导（不是笼统「没有认证」）。"""
    import app.services.etf_connectors.service as svc

    def raise_missing(*_args, **_kwargs):
        raise McpUserTokenMissing('用户尚未连接华泰柏瑞', provider='htbr')

    monkeypatch.setattr(svc, 'invoke_etf', raise_missing)
    out = ToolExecutor.run('htbr_manager_image', {}, server_ctx={'user_id': 7})
    assert out['status'] == 'success', out
    payload = json.loads(out['data'])
    assert payload['success'] is False
    assert '华泰柏瑞ETF' in payload['guidance']
    assert '数据连接' in payload['guidance']


def test_invalid_etf_key_returns_reconnect_guidance(monkeypatch):
    """Key 失效 / 上游 401：转成重新连接引导，不把原始异常抛给模型。"""
    import app.services.etf_connectors.service as svc

    def raise_auth(*_args, **_kwargs):
        raise EtfConnectorAuthError('易方达指数直通车鉴权失败（401）', provider='efund')

    monkeypatch.setattr(svc, 'invoke_etf', raise_auth)
    out = ToolExecutor.run('efund_etf_screen', {}, server_ctx={'user_id': 7})
    assert out['status'] == 'success', out
    payload = json.loads(out['data'])
    assert payload['success'] is False
    assert '易方达指数直通车' in payload['guidance']


def test_no_user_id_never_invokes_etf_upstream(monkeypatch):
    """没有服务端身份：直接报错，绝不回退系统 Key。"""
    import app.services.etf_connectors.service as svc

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError('无 user_id 时不应触达上游')

    monkeypatch.setattr(svc, 'invoke_etf', fail_if_called)
    out = ToolExecutor.run('htbr_manager_image', {}, server_ctx={})
    assert out['status'] == 'error'


def test_executor_uses_server_user_id_and_whitelisted_params(monkeypatch):
    """模型伪造的 user_id 无效；只有白名单业务参数透传给 invoke_etf。"""
    import app.services.etf_connectors.service as svc

    calls = []

    def fake_invoke(capability, params, *, user_id=None, scope=None):
        calls.append((capability, params, user_id))
        return {'ok': True}

    monkeypatch.setattr(svc, 'invoke_etf', fake_invoke)
    out = ToolExecutor.run(
        'efund_etf_screen',
        {'keyword': '沪深300', 'user_id': 999},
        server_ctx={'user_id': 7},
    )
    assert out['status'] == 'success', out
    assert calls == [('efund_etf_screen', {'keyword': '沪深300'}, '7')]


def test_etf_tools_registered_with_metadata():
    """8 个 ETF 工具都已进 TOOLS_METADATA 且声明 object schema。"""
    registered = {m['name']: m for m in tools.TOOLS_METADATA}
    for name in (
        'htbr_manager_image',
        'htbr_manager_viewpoint',
        'efund_etf_screen',
        'efund_stock_to_etf',
        'etfirst_realtime',
        'etfirst_market_heat',
        'fsfund_list_apis',
        'fsfund_schema',
    ):
        assert name in registered, name
        assert registered[name]['parameters']['type'] == 'object'
