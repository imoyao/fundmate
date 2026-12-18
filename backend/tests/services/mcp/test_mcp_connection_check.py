# -*- coding: utf-8 -*-
"""连接校验（S5f）回归网。

判定口径：校验 = 用户自己的凭据真的能调通上游并报出工具清单，不是表里有行凭据。
覆盖四条：
- 握手 + tools/list 全链路走真 ``McpTransport``（只把 HTTP 打桩）——桩只认协议形状，
  与真实报文同构（initialize → notifications/initialized → tools/list）；
- 没连过 ⇒ ``McpUserTokenMissing``（响亮失败，不回退系统 Token）；
- 上游拒绝（401）⇒ 类型化 ``McpError``，文案可直接展示；
- tzzb provider 的鉴权形状：Bearer 头、空 token 不伪造占位值、工具名未采样时拒绝直调。
"""

import json
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.services.mcp import connection_check
from app.services.mcp.connection_check import check_connection
from app.services.mcp.errors import McpError, McpUserTokenMissing
from app.services.mcp.providers.tzzb import TzzbProvider
from app.services.mcp.user_credentials import save_oauth_token, save_static_token


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


_TOOLS = [
    {'name': 'list_accounts', 'description': '发现上游账户'},
    {'name': 'get_positions', 'description': '查询持仓'},
    {'description': '缺 name 的畸形条目应被丢弃'},
]


def _fake_response(payload, status=200, sse=False):
    if sse:
        text = 'event: message\ndata: ' + json.dumps(payload) + '\n\n'
        return SimpleNamespace(
            status_code=status, headers={'content-type': 'text/event-stream'}, text=text, json=lambda: payload
        )
    return SimpleNamespace(
        status_code=status,
        headers={'content-type': 'application/json'},
        text=json.dumps(payload),
        json=lambda: payload,
    )


@pytest.fixture
def fake_upstream_tools(monkeypatch):
    """把传输层的 HTTP 打成桩：只认 MCP 协议形状（不 import requests、不出网）。"""
    calls = []

    def fake_post_factory(provider, token, route=None):
        def post(payload, sid):
            calls.append({'payload': payload, 'sid': sid, 'token': token, 'route': route})
            method = payload.get('method')
            if method == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            if method == 'notifications/initialized':
                return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})
            if method == 'tools/list':
                return _fake_response({'result': {'tools': _TOOLS}})
            raise AssertionError(f'意外的 MCP 方法：{method}')

        return post

    monkeypatch.setattr(connection_check, '_post_factory', fake_post_factory)
    return calls


@pytest.fixture
def qieman_key(db):
    save_static_token(1, 'qieman', 'user-key-1')


def test_check_returns_normalized_tools(fake_upstream_tools, qieman_key):
    result = check_connection('qieman', 1)

    assert result['provider'] == 'qieman'
    assert result['tool_count'] == 2
    assert [tool['name'] for tool in result['tools']] == ['list_accounts', 'get_positions']
    # 链路必须真的握手 + 拉清单（不是读缓存编数据）
    methods = [call['payload'].get('method') for call in fake_upstream_tools]
    assert methods == ['initialize', 'notifications/initialized', 'tools/list']


def test_check_requires_user_credential(fake_upstream_tools):
    with pytest.raises(McpUserTokenMissing):
        check_connection('qieman', 42)


def test_check_upstream_reject_is_typed(fake_upstream_tools, qieman_key, monkeypatch):
    def broken_factory(provider, token, route=None):
        def post(payload, sid):
            return _fake_response({'error': 'denied'}, status=401)

        return post

    monkeypatch.setattr(connection_check, '_post_factory', broken_factory)
    with pytest.raises(McpError) as excinfo:
        check_connection('qieman', 1)
    assert excinfo.value.user_message


def test_check_parses_sse_frame(fake_upstream_tools, qieman_key, monkeypatch):
    def sse_factory(provider, token, route=None):
        def post(payload, sid):
            if payload.get('method') == 'tools/list':
                return _fake_response({'result': {'tools': _TOOLS}}, sse=True)
            if payload.get('method') == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})

        return post

    monkeypatch.setattr(connection_check, '_post_factory', sse_factory)
    result = check_connection('qieman', 1)
    assert result['tool_count'] == 2


def _sse_bytes_response(payload, *, crlf=False, preamble=False):
    """真实形状的 SSE 响应：``content`` 是 UTF-8 字节，``text`` 是 requests 按
    ISO-8859-1 解出的乱码（HTTP 规范对「无 charset」的默认猜测，实测金牛网关即如此）。"""
    sep = '\r\n' if crlf else '\n'
    body = ''
    if preamble:
        body += f'event: ping{sep}data: {{}}{sep}{sep}'
    body += f'event: message{sep}data: {json.dumps(payload, ensure_ascii=False)}{sep}{sep}'
    raw = body.encode('utf-8')
    return SimpleNamespace(
        status_code=200,
        headers={'content-type': 'text/event-stream'},
        content=raw,
        text=raw.decode('latin-1'),
        json=lambda: payload,
    )


def test_tools_list_parses_crlf_framed_sse():
    """上游用 ``\\r\\n\\r\\n`` 分帧：旧的 ``split('\\n\\n')`` 切不开，整块被当一帧。

    2026-12-03 金牛网关实测：修复前这里一律抛「不是可解析的 SSE 帧」。
    """
    resp = _sse_bytes_response({'result': {'tools': _TOOLS}}, crlf=True)

    tools = connection_check._tools_from_response(resp, 'jnami')

    assert [t['name'] for t in tools if t.get('name')] == ['list_accounts', 'get_positions']


def test_tools_list_decodes_utf8_when_charset_missing():
    """无 charset 的 SSE：``resp.text`` 是 ISO-8859-1 乱码，中文会把 JSON 从中间折断。"""
    payload = {'result': {'tools': [{'name': 'query_product', 'description': '按产品名称模糊匹配'}]}}
    resp = _sse_bytes_response(payload, crlf=True)
    # 前提校验：text 确实是乱码，否则这条用例没在测它想测的东西
    assert '按产品名称' not in resp.text

    tools = connection_check._tools_from_response(resp, 'jnami')

    assert tools[0]['description'] == '按产品名称模糊匹配'


def test_tools_list_ignores_non_result_sse_events():
    """多事件流（ping 在前）：必须取到含 ``result.tools`` 的那帧，不能只拿第一条 data 行。"""
    resp = _sse_bytes_response({'result': {'tools': _TOOLS}}, crlf=True, preamble=True)

    tools = connection_check._tools_from_response(resp, 'jnami')

    assert [t['name'] for t in tools if t.get('name')] == ['list_accounts', 'get_positions']


def test_tzzb_auth_headers_bearer_shape():
    provider = TzzbProvider()
    assert provider.auth_headers('tok-1') == {'Authorization': 'Bearer tok-1'}
    # 空 token 不伪造占位值（基类红线）
    assert provider.auth_headers('') == {}


def test_tzzb_tool_for_refuses_unsampled_tools():
    provider = TzzbProvider()
    with pytest.raises(KeyError):
        provider.tool_for('list_accounts')


def test_qieman_oauth_credential_routes_to_partner_gateway(fake_upstream_tools, db):
    """OAuth 凭据的 verify 必须打 partner 网关 + Bearer，不能拿去平台端点（#3304）。"""
    save_oauth_token(
        1, 'qieman', access_token='oauth-token-1', token_endpoint='https://stargate-partner.yingmi.com/oauth/token'
    )

    check_connection('qieman', 1)

    # 桩收到 route = (partner 端点, Bearer 头)；Origin/Referer 齐全（WAF 判来源）
    route = fake_upstream_tools[0]['route']
    assert route is not None
    url, headers = route
    assert url == 'https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman'
    assert headers['Authorization'] == 'Bearer oauth-token-1'
    assert headers['Origin'] == url
    assert headers['Referer'] == url + '/'

    # 同一 token 不能再带 x-api-key 形状（两种凭据语义不同，混用即假连接）
    assert 'x-api-key' not in headers


def test_qieman_static_credential_keeps_platform_endpoint(fake_upstream_tools, qieman_key):
    """static_token 凭据走 provider 默认端点（route=None），平台数据面行为不变。"""
    check_connection('qieman', 1)
    assert fake_upstream_tools[0]['route'] is None


def test_tzzb_oauth_credential_falls_back_to_default_endpoint(fake_upstream_tools, db):
    """未登记路由的 OAuth provider（tzzb）回落默认端点——其 OAuth 与数据面同主机。"""
    save_oauth_token(1, 'tzzb', access_token='tzzb-token-1', token_endpoint='https://tzzb.10jqka.com.cn/oauth2/token')

    check_connection('tzzb', 1)

    assert fake_upstream_tools[0]['route'] is None
    assert fake_upstream_tools[0]['token'] == 'tzzb-token-1'


# ── refresh_catalog（B2 采样目录定期刷新）────────────────────────────────


def _system_tokens(monkeypatch, qieman='sys-key', wind='sys-wind'):
    """refresh_catalog 走系统级凭据（无用户上下文）：直接给 env。"""
    monkeypatch.setenv('QIEMAN_API_KEY', qieman)
    monkeypatch.setenv('WIND_MCP_TOKEN', wind)


def test_refresh_catalog_syncs_all_registered_domains(fake_upstream_tools, db, monkeypatch):
    _system_tokens(monkeypatch)
    from app.services.mcp.connection_check import CATALOG_REFRESH_PROVIDERS, refresh_catalog

    results = refresh_catalog()
    assert set(results) == set(CATALOG_REFRESH_PROVIDERS)
    assert all('synced' in r for r in results.values()), results
    # 采样真的落库（含 input_schema 列——'{}' 也是列存在，桥按 schema 暴露）
    from app.models.mcp_provider_tool import McpProviderTool

    rows = db.query(McpProviderTool).filter(McpProviderTool.provider == 'wind_stock').all()
    assert {r.tool_name for r in rows} == {'list_accounts', 'get_positions'}


def test_refresh_catalog_skips_domains_without_system_token(fake_upstream_tools, db, monkeypatch):
    _system_tokens(monkeypatch, qieman='')
    monkeypatch.delenv('QIEMAN_API_KEY', raising=False)
    from app.services.mcp.connection_check import refresh_catalog

    results = refresh_catalog(['qieman', 'wind_stock'])
    assert 'skipped' in results['qieman'], '凭据缺失 = skip（warn 留痕），不是 error 也不是故障'
    assert 'synced' in results['wind_stock']


def test_refresh_catalog_isolates_single_domain_failure(fake_upstream_tools, db, monkeypatch):
    _system_tokens(monkeypatch)

    original = connection_check._tools_from_response

    def flaky(resp, provider_name):
        if provider_name == 'wind_fund':
            raise McpError('上游 500（已脱敏）', provider=provider_name)
        return original(resp, provider_name)

    monkeypatch.setattr(connection_check, '_tools_from_response', flaky)
    from app.services.mcp.connection_check import refresh_catalog

    results = refresh_catalog()
    assert 'synced' in results['qieman'], '单域失败不得拖垮其余域'
    assert 'error' in results['wind_fund']
    assert 'synced' in results['wind_stock']


# ── 一张卡覆盖多域（#1679：万得）────────────────────────────────────────────
def test_wind_card_samples_every_vserver(fake_upstream_tools, db):
    """用户连 ``wind`` 一张卡 ⇒ 聚合网关 + 三个直连域都要采样（否则 Agent 装不上工具）。

    只问聚合网关拿到的是 2 个网关工具；白名单里那 16 条（``wind_stock`` / ``wind_fund`` /
    ``wind_index``）按 provider 匹配采样行 ⇒ 永远不会装载（用户连了却用不了）。
    """
    save_static_token(1, 'wind', 'user-wind-token')

    result = check_connection('wind', 1)

    assert set(result['domains']) == {'wind', 'wind_stock', 'wind_fund', 'wind_index'}
    # ``tools`` 是并集（视图回给前端看）；``domains`` 是各域各自那份（落库要归到各 provider）
    assert result['tool_count'] == len(result['tools'])
    for domain, tools in result['domains'].items():
        assert [t['name'] for t in tools] == ['list_accounts', 'get_positions'], domain
    # 每个 vserver 都真的握手 + tools/list 了一次（不是拿一份顶四份）
    list_calls = [c for c in fake_upstream_tools if c['payload'].get('method') == 'tools/list']
    assert len(list_calls) == 4


def test_card_without_domains_is_single_provider(fake_upstream_tools, qieman_key):
    """没有分域的卡（且慢）行为不变：只有 ``provider`` + ``tools``，不凭空造出 ``domains``。"""
    result = check_connection('qieman', 1)

    assert 'domains' not in result
    assert result['provider'] == 'qieman'
