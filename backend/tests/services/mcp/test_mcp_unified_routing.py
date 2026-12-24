# -*- coding: utf-8 -*-
"""统一连接选路回归网（2026-12-18「Token 失效假象」根因）。

一个 provider 的 OAuth 用户凭据与 API Key 凭据指向不同网关。web 校验、数据同步、
Agent 工具三条链路必须经同一个选路入口（oauth_connection_routes.resolve_user_route），
否则会出现「web 测试连接正常、Agent 却报 Token 失效」——Agent 曾写死默认端点，把
OAuth token 当 x-api-key 打到平台网关 -> 401「无效的 API Key」。

钉三条：
- 统一入口对 OAuth 凭据选 partner 网关 + Bearer，对 static / 无身份回落默认端点；
- Agent 传输构造真的把该 route 传给 _post_factory（不是写死 None）；
- token 变化或认证方式切换（网关 URL 变化）时传输实例必须重建，不串用旧会话。
"""

from cryptography.fernet import Fernet

from app.services.ai_recognizer import tools_mcp_support
from app.services.mcp.oauth_connection_routes import resolve_user_route
from app.services.mcp.user_credentials import save_oauth_token


def _cred_env(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


def test_resolve_user_route_oauth_goes_partner_gateway(monkeypatch, db):
    """统一入口：qieman OAuth 凭据 -> partner 端点 + Bearer，绝不带 x-api-key。"""
    _cred_env(monkeypatch)
    save_oauth_token(
        7, 'qieman', access_token='oauth-token-7', token_endpoint='https://stargate-partner.yingmi.com/oauth/token'
    )

    route = resolve_user_route('qieman', 7, 'oauth-token-7')

    assert route is not None
    url, headers = route
    assert url == 'https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman'
    assert headers['Authorization'] == 'Bearer oauth-token-7'
    assert 'x-api-key' not in headers


def test_resolve_user_route_static_or_anonymous_uses_default(monkeypatch, db):
    """static_token 凭据 / 无用户身份都回落默认端点（route=None），平台行为不变。"""
    _cred_env(monkeypatch)
    assert resolve_user_route('qieman', None, 'platform-key') is None
    # 用户 8 无 qieman 凭据 -> credential_auth_type=None -> 默认端点
    assert resolve_user_route('qieman', 8, 'some-token') is None


def test_agent_transport_passes_partner_route_to_post_factory(monkeypatch, db):
    """Agent 传输构造必须用统一选路的 route，而不是写死 None（根因钉子）。"""
    _cred_env(monkeypatch)
    save_oauth_token(
        9, 'qieman', access_token='oauth-token-9', token_endpoint='https://stargate-partner.yingmi.com/oauth/token'
    )
    seen = []

    def fake_post_factory(provider, token, route=None):
        seen.append({'token': token, 'route': route})
        return lambda payload, sid: None

    monkeypatch.setattr(tools_mcp_support, '_post_factory', fake_post_factory)
    tools_mcp_support._agent_transports.clear()  # 隔离进程级缓存

    tools_mcp_support.build_agent_transport('qieman', 'oauth-token-9', 9)

    assert seen and seen[-1]['route'] is not None
    url, headers = seen[-1]['route']
    assert url == 'https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman'
    assert headers['Authorization'] == 'Bearer oauth-token-9'


def test_agent_transport_rebuilds_when_route_changes(monkeypatch, db):
    """同 token 但认证方式切换（网关 URL 变化）时，传输实例必须重建，不复用旧会话。"""
    _cred_env(monkeypatch)
    seen = []

    def fake_post_factory(provider, token, route=None):
        seen.append(route[0] if route else None)
        return lambda payload, sid: None

    monkeypatch.setattr(tools_mcp_support, '_post_factory', fake_post_factory)
    tools_mcp_support._agent_transports.clear()

    calls = []

    def fake_route(provider, user_id, token):
        return calls.pop(0)

    monkeypatch.setattr(tools_mcp_support, 'resolve_user_route', fake_route)

    calls.append(('https://stargate.yingmi.com/mcp/v2', {'x-api-key': 't'}))
    t1 = tools_mcp_support.build_agent_transport('qieman', 't', 9)
    calls.append(('https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman', {'Authorization': 'Bearer t'}))
    t2 = tools_mcp_support.build_agent_transport('qieman', 't', 9)

    assert seen == ['https://stargate.yingmi.com/mcp/v2', 'https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman']
    assert t1 is not t2, '网关变化时不能复用旧 transport'


def test_agent_transport_caches_multiple_tokens_per_provider(monkeypatch):
    """多用户（多 token）并存：不能被同一 provider 的单槽缓存互相顶掉重建。"""
    built = []

    def fake_post_factory(provider, token, route=None):
        built.append(token)
        return lambda payload, sid: None

    monkeypatch.setattr(tools_mcp_support, '_post_factory', fake_post_factory)
    monkeypatch.setattr(tools_mcp_support, 'resolve_user_route', lambda provider, user_id, token: None)
    tools_mcp_support._agent_transports.clear()

    t1 = tools_mcp_support.build_agent_transport('qieman', 'token-a', 1)
    t2 = tools_mcp_support.build_agent_transport('qieman', 'token-b', 2)
    t1_again = tools_mcp_support.build_agent_transport('qieman', 'token-a', 1)

    assert built == ['token-a', 'token-b']
    assert t1_again is t1
    assert t2 is not t1


def test_agent_transport_rebuilds_when_headers_change_at_same_url(monkeypatch):
    """同 URL 但鉴权头变化（同 token 重新连接）也必须重建，不能复用旧头。"""
    seen = []
    routes = [
        ('https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman', {'Authorization': 'Bearer old'}),
        ('https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman', {'Authorization': 'Bearer new'}),
    ]

    def fake_post_factory(provider, token, route=None):
        seen.append(route)
        return lambda payload, sid: None

    monkeypatch.setattr(tools_mcp_support, '_post_factory', fake_post_factory)
    monkeypatch.setattr(tools_mcp_support, 'resolve_user_route', lambda provider, user_id, token: routes.pop(0))
    tools_mcp_support._agent_transports.clear()

    t1 = tools_mcp_support.build_agent_transport('qieman', 'same-token', 9)
    t2 = tools_mcp_support.build_agent_transport('qieman', 'same-token', 9)

    assert seen[0][1]['Authorization'] == 'Bearer old'
    assert seen[1][1]['Authorization'] == 'Bearer new'
    assert t1 is not t2
