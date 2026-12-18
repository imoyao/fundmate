# -*- coding: utf-8 -*-
"""MCP 连接管理 API 回归（S5c）。

重点不是"接口能返回 200"，而是：

- 所有读写都按 ``g.current_user`` 隔离，请求里传 user_id 也不生效；
- 回调免登录但 state 一次性，重放必须 400；
- 未登记的 provider 不接受写库。
"""

import json
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from loguru import logger

from app.core.auth import _is_public
from app.domains.users.models import User
from app.services.mcp import oauth
from app.services.mcp.user_credentials import load_credential, save_static_token


@pytest.fixture(autouse=True)
def credential_key(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')
    monkeypatch.delenv('MCP_TZZB_CLIENT_ID', raising=False)
    monkeypatch.setenv('MCP_OAUTH_REDIRECT_URI', 'http://127.0.0.1:5000/api/mcp/oauth/callback/')
    yield


@pytest.fixture
def fake_upstream(monkeypatch):
    def fake_post(url, data, as_json=False):
        if url.endswith('/register'):
            return {'client_id': 'api-client-1'}
        if url.endswith('/token'):
            return {'access_token': 'api-access', 'expires_in': 3600}
        if url.endswith('/revoke'):
            return {}
        raise AssertionError(url)

    monkeypatch.setattr(oauth, '_http_post', fake_post)


def test_cors_allows_credentials_for_oauth_binding_cookie(client):
    """跨源 app → api 部署必须允许凭据，否则 begin 下发的 cookie 浏览器存不下来。"""
    resp = client.open(
        '/api/mcp/oauth/begin/',
        method='OPTIONS',
        headers={
            'Origin': 'http://localhost:8848',
            'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'content-type,authorization',
        },
    )
    assert resp.headers.get('Access-Control-Allow-Credentials') == 'true'
    assert resp.headers.get('Access-Control-Allow-Origin') == 'http://localhost:8848'


def test_callback_path_is_public_but_connections_are_not():
    assert _is_public('/api/mcp/oauth/callback/', 'GET') is True
    assert _is_public('/api/mcp/connections/', 'GET') is False
    assert _is_public('/api/mcp/oauth/begin/', 'POST') is False


def test_list_connections_is_scoped_to_current_user(client, db):
    other = User(username='mcp-other', family_id=1)
    db.add(other)
    db.flush()
    db.commit()
    save_static_token(other.id, 'qieman', 'other-user-key')

    resp = client.get('/api/mcp/connections/')
    assert resp.status_code == 200
    assert resp.get_json()['data'] == []

    # 请求里传 user_id 也不能改变归属（视图只认 g.current_user）
    resp = client.post(
        '/api/mcp/connections/static/', json={'provider': 'qieman', 'api_key': 'my-key', 'user_id': other.id}
    )
    assert resp.status_code == 200
    listing = client.get('/api/mcp/connections/').get_json()['data']
    assert [row['provider'] for row in listing] == ['qieman']
    assert load_credential(other.id, 'qieman').token == 'other-user-key'


def test_static_connect_rejects_unregistered_provider(client):
    resp = client.post('/api/mcp/connections/static/', json={'provider': 'evil.example.com', 'api_key': 'x'})
    assert resp.status_code == 422


def test_disconnect_deletes_credential(client):
    client.post('/api/mcp/connections/static/', json={'provider': 'qieman', 'api_key': 'to-delete'})
    assert client.get('/api/mcp/connections/').get_json()['data']

    resp = client.delete('/api/mcp/connections/qieman/')
    assert resp.status_code == 200
    assert client.get('/api/mcp/connections/').get_json()['data'] == []


def test_oauth_begin_callback_and_replay(client, fake_upstream):
    begin_resp = client.post('/api/mcp/oauth/begin/', json={'provider': 'tzzb'})
    assert begin_resp.status_code == 200
    data = begin_resp.get_json()['data']
    params = parse_qs(urlparse(data['authorization_url']).query)
    state = params['state'][0]
    assert params['code_challenge_method'] == ['S256']

    callback_resp = client.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert callback_resp.status_code == 302
    assert 'mcp_connected=1' in callback_resp.headers['Location']

    listing = client.get('/api/mcp/connections/').get_json()['data']
    assert [row['provider'] for row in listing] == ['tzzb']

    # 重放：state 已消费，必须 400 而不是再次写库
    replay = client.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert replay.status_code == 400


def test_callback_view_logs_why_state_is_unresolvable(client, fake_upstream):
    """回调失败必须在**视图层**也留痕，且文案指向真实原因。

    2026-12-10 事故里用户拿到的是「oauth 授权已失效，请更新 Token」；同一层的
    另一句旧文案「授权回调参数不完整」同样是误导——参数是全的，只是 state 查不到
    （已消费 / 已过期清理 / 伪造）。两句都会把人推向错误的排查方向，且不留一行
    日志，事后只能靠反查数据库。
    """
    captured: list = []
    sink_id = logger.add(lambda message: captured.append(str(message)), level='WARNING')
    try:
        # ① 参数齐全、但 state 在库里查不到
        resp = client.get('/api/mcp/oauth/callback/?state=' + 'Q' * 43 + '&code=auth-code')
        # ② 参数本身缺失（上游没把 code 带回来）
        resp_partial = client.get('/api/mcp/oauth/callback/?state=' + 'Q' * 43)
    finally:
        logger.remove(sink_id)

    text = ''.join(captured)

    assert resp.status_code == 400
    assert '已失效' in resp.get_json()['message']
    assert '反查不到 provider' in text  # 变异：删掉 resolve_callback_provider 里的 logger.warning 即红

    assert resp_partial.status_code == 400
    assert '缺少 state 或 code' in resp_partial.get_json()['message']
    assert '回调参数不完整' in text
    assert 'has_code=False' in text


def test_oauth_browser_binding_cookie_blocks_foreign_browser(client, app, fake_upstream):
    """begin 下发的绑定 cookie 必须拦住「攻击者发起、受害者完成」的回调。"""
    begin_resp = client.post('/api/mcp/oauth/begin/', json={'provider': 'tzzb'})
    assert begin_resp.status_code == 200
    set_cookie = begin_resp.headers['Set-Cookie']
    assert 'mcp_oauth_browser=' in set_cookie
    assert 'HttpOnly' in set_cookie
    assert 'SameSite=Lax' in set_cookie
    assert 'Path=/api/mcp/oauth' in set_cookie
    state = parse_qs(urlparse(begin_resp.get_json()['data']['authorization_url']).query)['state'][0]

    # 另一个浏览器（没有绑定 cookie）拿到攻击者的 URL：必须 400，且不能烧掉 state。
    victim = app.test_client()
    foreign = victim.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert foreign.status_code == 400
    assert client.get('/api/mcp/connections/').get_json()['data'] == []

    # 真正发起者的浏览器仍能完成授权。
    own = client.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert own.status_code == 302
    listing = client.get('/api/mcp/connections/').get_json()['data']
    assert [row['provider'] for row in listing] == ['tzzb']


def test_oauth_callback_redirect_uses_hash_route(client, fake_upstream):
    """回跳必须落 hash 路由：本项目 VITE_ROUTER_HISTORY=hash。

    普通路径 ``/settings/mcp-connections?...`` 会让 SPA 加载后 hash 为空 →
    路由守卫重定向到登录页，用户授权成功却看不到结果。query 必须在 hash 段内，
    Vue Router 的 ``useRoute().query`` 才读得到（页面据此弹一次性成功提示）。
    """
    begin_resp = client.post('/api/mcp/oauth/begin/', json={'provider': 'tzzb'})
    state = parse_qs(urlparse(begin_resp.get_json()['data']['authorization_url']).query)['state'][0]
    callback_resp = client.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert callback_resp.status_code == 302

    location = callback_resp.headers['Location']
    path, separator, raw_query = urlparse(location).fragment.partition('?')
    assert path == '/settings/mcp-connections', location
    assert separator == '?', location
    assert parse_qs(raw_query) == {
        'mcp_connected': ['1'],
        'provider': ['tzzb'],
    }


def test_oauth_callback_redirect_honors_env_override(client, fake_upstream, monkeypatch):
    """history 模式部署可用 env 覆盖默认 hash 路径，但仍拒绝外链。"""
    monkeypatch.setenv('MCP_OAUTH_SUCCESS_REDIRECT', '/custom/landing')
    begin_resp = client.post('/api/mcp/oauth/begin/', json={'provider': 'tzzb'})
    state = parse_qs(urlparse(begin_resp.get_json()['data']['authorization_url']).query)['state'][0]
    resp = client.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert resp.headers['Location'].startswith('/custom/landing?')

    monkeypatch.setenv('MCP_OAUTH_SUCCESS_REDIRECT', 'https://evil.example/')
    begin_resp = client.post('/api/mcp/oauth/begin/', json={'provider': 'tzzb'})
    state = parse_qs(urlparse(begin_resp.get_json()['data']['authorization_url']).query)['state'][0]
    resp = client.get(f'/api/mcp/oauth/callback/?state={state}&code=auth-code')
    assert resp.headers['Location'].startswith('/#/settings/mcp-connections?')


def test_oauth_begin_rejects_non_oauth_provider(client):
    # qieman 已升级为 OAuth provider（#3304）；「只读数据面」的 wind 仍应被拒
    resp = client.post('/api/mcp/oauth/begin/', json={'provider': 'wind'})
    assert resp.status_code == 422


def _stub_upstream_tools(monkeypatch):
    """把连接校验的 HTTP 细节打桩：只认 MCP 协议形状，不出网。"""
    from types import SimpleNamespace

    from app.services.mcp import connection_check

    def factory(provider, token, route=None):
        def post(payload, sid):
            method = payload.get('method')
            if method == 'tools/list':
                body = json.dumps({'result': {'tools': [{'name': 'list_accounts', 'description': '发现上游账户'}]}})
                payload = json.loads(body)
                return SimpleNamespace(
                    status_code=200, headers={'content-type': 'application/json'}, text=body, json=lambda: payload
                )
            if method == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})

        return post

    monkeypatch.setattr(connection_check, '_post_factory', factory)


def test_verify_requires_connection(client, monkeypatch):
    """没连过的服务校验必须 422，文案直接可读（不是 500 或空响应）。"""
    _stub_upstream_tools(monkeypatch)
    resp = client.post('/api/mcp/connections/tzzb/verify/')
    assert resp.status_code == 422
    message = resp.get_json()['message']
    assert 'Token' in message  # 文案直接可读：指出需要用户本人的 Token
    assert 'tzzb' in message


def test_verify_returns_upstream_tools(client, db, monkeypatch):
    """连接后校验返回上游工具清单 —— 「连接之后能干什么」的直接回答。"""
    _stub_upstream_tools(monkeypatch)
    save_static_token(1, 'qieman', 'user-key-1')
    resp = client.post('/api/mcp/connections/qieman/verify/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['tool_count'] == 1
    assert data['tools'][0]['name'] == 'list_accounts'
    assert 'description' in data['tools'][0]


def test_verify_rejects_unknown_provider(client):
    assert client.post('/api/mcp/connections/nope/verify/').status_code == 422


def test_verify_persists_tool_catalog(client, db, monkeypatch):
    """verify 成功后工具目录落库（S5g）——断网/未在线也能从库里读回。"""
    from app.services.mcp.tools_catalog import list_tools

    _stub_upstream_tools(monkeypatch)
    save_static_token(1, 'qieman', 'user-key-1')
    assert client.post('/api/mcp/connections/qieman/verify/').status_code == 200
    assert [tool['name'] for tool in list_tools('qieman')] == ['list_accounts']


def test_tools_endpoint_annotates_capabilities(client, db, monkeypatch):
    """目录端点：库里工具附能力标注；未命中的工具 capabilities 为空数组。"""
    from app.services.mcp.tools_catalog import sync_tools

    # tzzb 真机采样过的名字 queryFundAccount → 账户管理；未登记名字无标注
    sync_tools(
        'tzzb',
        [{'name': 'queryFundAccount', 'description': '查询账户'}, {'name': 'unknown_tool', 'description': '未登记'}],
    )
    resp = client.get('/api/mcp/connections/tzzb/tools/')
    assert resp.status_code == 200
    tools = resp.get_json()['data']['tools']
    by_name = {tool['name']: tool for tool in tools}
    assert by_name['queryFundAccount']['capabilities'] == ['账户管理']
    assert by_name['unknown_tool']['capabilities'] == []


def test_tools_endpoint_rejects_unknown_provider(client):
    assert client.get('/api/mcp/connections/nope/tools/').status_code == 422


def test_tools_endpoint_handles_connector_without_mcp_provider(client, db):
    """扫码连接器（ttfund）不在 MCP provider 注册表：目录端点返回 200 空目录而非 500。"""
    resp = client.get('/api/mcp/connections/ttfund/tools/')
    assert resp.status_code == 200
    assert resp.get_json()['data'] == {'provider': 'ttfund', 'tools': []}


def test_static_connect_accepts_etf_connector_provider(client, db):
    resp = client.post('/api/mcp/connections/static/', json={'provider': 'efund', 'api_key': 'efund-key'})
    assert resp.status_code == 200
    assert load_credential(1, 'efund').token == 'efund-key'


def test_disconnect_etf_connector_provider(client, db):
    client.post('/api/mcp/connections/static/', json={'provider': 'htbr', 'api_key': 'htbr-key'})
    assert client.delete('/api/mcp/connections/htbr/').status_code == 200
    assert load_credential(1, 'htbr') is None


def test_tools_and_links_accept_etf_connector_provider(client, db):
    assert client.get('/api/mcp/connections/efund/tools/').status_code == 200
    links = client.get('/api/mcp/connections/efund/links/')
    assert links.status_code == 200
    assert links.get_json()['data'] == {'provider': 'efund', 'links': []}


def test_verify_etf_provider_uses_user_key_and_returns_capabilities(client, db, monkeypatch):
    from app.services.etf_connectors import CAPABILITIES
    from app.services.etf_connectors import service as etf_service

    seen = {}

    class FakeConnector:
        def verify(self, token):
            seen['token'] = token
            return {'provider': 'efund', 'ok': True}

    monkeypatch.setattr(etf_service, '_connector', lambda provider: FakeConnector())
    save_static_token(1, 'efund', 'user-efund-key')
    resp = client.post('/api/mcp/connections/efund/verify/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert seen['token'] == 'user-efund-key'
    assert data['provider'] == 'efund'
    assert data['tool_count'] == 6
    assert {tool['name'] for tool in data['tools']} == {cap.key for cap in CAPABILITIES if cap.provider == 'efund'}


def test_verify_etf_provider_requires_user_credential(client, db):
    assert client.post('/api/mcp/connections/efund/verify/').status_code == 422


def test_verify_etf_provider_auth_error_is_400(client, db, monkeypatch):
    from app.services.etf_connectors import service as etf_service
    from app.services.etf_connectors.base import EtfConnectorAuthError

    class FailingConnector:
        def verify(self, token):
            raise EtfConnectorAuthError('易方达指数直通车鉴权失败（KEY_INVALID）', provider='efund')

    monkeypatch.setattr(etf_service, '_connector', lambda provider: FailingConnector())
    save_static_token(1, 'efund', 'bad-key')
    assert client.post('/api/mcp/connections/efund/verify/').status_code == 400


# ── 数据同步路由（#3304）──


@pytest.fixture
def tzzb_sync_key(db):
    save_static_token(1, 'tzzb', 'user-key-1')


@pytest.fixture
def sync_ledger(db):
    """绑定落点用的真实 ledger（bind 校验 family 归属，须真实落库）。"""
    from app.domains.ledgers.models import Ledger

    ledger = Ledger(name='同步落点测试账本', ledger_type='stock', family_id=1)
    db.add(ledger)
    db.commit()
    db.flush()
    return ledger.id


@pytest.fixture
def inline_sync_worker(monkeypatch):
    """把同步任务的 worker 线程改成**同步执行**，让「POST → GET」两步可断言。

    异步化之后 POST 一返回就断线程，测试若真起线程就是竞态：断言绑定/审计时
    worker 可能还没跑完。替换 ``_spawn`` 这一缝（而不是打桩整个 dispatch）才能
    同时保住「真的跑了 run_sync」「真的写了任务行」两件事。
    """
    from app.services.mcp import sync_task

    monkeypatch.setattr(sync_task, '_spawn', lambda task_id: sync_task._run(task_id))


def _status_of(client, provider: str, task_id: int):
    resp = client.get(f'/api/mcp/connections/{provider}/sync/{task_id}/')
    assert resp.status_code == 200
    return resp.get_json()['data']


def _stub_sync_upstream(monkeypatch, responses):
    """把同步流的 HTTP 打成桩：tools/call 按工具名返回配置载荷。"""
    from types import SimpleNamespace

    from app.services.mcp import sync_flow

    def factory(provider, token, route=None):
        def post(payload, sid):
            method = payload.get('method')
            if method == 'initialize':
                return SimpleNamespace(status_code=200, headers={}, text='{}', json=lambda: {'result': {}})
            if method == 'notifications/initialized':
                return SimpleNamespace(status_code=200, headers={}, text='', json=lambda: {})
            if method == 'tools/call':
                name = payload['params']['name']
                text = responses[name]
                return SimpleNamespace(
                    status_code=200,
                    headers={'content-type': 'application/json'},
                    text=json.dumps({'result': {'isError': False, 'content': [{'type': 'text', 'text': text}]}}),
                    json=lambda: {'result': {'isError': False, 'content': [{'type': 'text', 'text': text}]}},
                )
            raise AssertionError(f'意外的 MCP 方法：{method}')

        return post

    monkeypatch.setattr(sync_flow, '_post_factory', factory)


def test_accounts_requires_connection(client, monkeypatch):
    """没连过就拉账户清单 = 422，文案可读。"""
    resp = client.post('/api/mcp/connections/tzzb/accounts/')
    assert resp.status_code == 422
    assert 'Token' in resp.get_json()['message']


def test_sync_rejects_empty_selection(client, tzzb_sync_key):
    """双层校验的 API 侧：不选账户连请求体校验都过不了（pydantic min_length）。"""
    resp = client.post('/api/mcp/connections/tzzb/sync/', json={'accounts': [], 'ledger_id': 1})
    assert resp.status_code == 422


def test_sync_rejects_unknown_provider(client):
    resp = client.post(
        '/api/mcp/connections/nope/sync/',
        json={'accounts': [{'group': 'fund_key', 'id': '1'}], 'ledger_id': 1},
    )
    assert resp.status_code == 422


def test_sync_happy_path_returns_assessment(client, tzzb_sync_key, sync_ledger, monkeypatch, inline_sync_worker):
    """POST 建任务即 202，轮询拿到对账结论（只比对、不写账本）。"""
    from app.core.database import user_session
    from app.models.mcp_sync_audit import McpSyncAudit

    _stub_sync_upstream(
        monkeypatch,
        {
            'queryStockPosition': json.dumps(
                {
                    'totalAsset': '1000',
                    'totalMarketValue': '900',
                    'holdings': [
                        {'stockCode': '159316', 'stockName': '创新药E', 'marketValue': '900', 'holdQuantity': '900'}
                    ],
                }
            )
        },
    )
    resp = client.post(
        '/api/mcp/connections/tzzb/sync/',
        json={
            'accounts': [{'group': 'fund_key', 'id': '80381665'}],
            'ledger_id': sync_ledger,
        },
    )
    assert resp.status_code == 202
    task = resp.get_json()['data']
    # 202 的语义恒定是「刚建好、running」，不因上游快慢而变
    assert task['status'] == 'running'
    assert task['result'] is None

    data = _status_of(client, 'tzzb', task['task_id'])
    assert data['status'] == 'success'
    result = data['result']
    # 本地该账本没有持仓 ⇒ 低置信，但理由是「还没有持仓」而不是「绑错」
    assert result['confidence'] == 'low'
    assert result['ledger_state'] == 'empty'
    assert result['wrote'] is False
    assert result['rows'][0]['code'] == '159316'
    assert result['rows'][0]['status'] == 'only_upstream'
    with user_session() as session:
        row = session.query(McpSyncAudit).order_by(McpSyncAudit.id.desc()).first()
    assert row is not None
    assert row.tool == 'queryStockPosition'


def test_sync_binds_ledger_and_audits_it(client, tzzb_sync_key, sync_ledger, monkeypatch, inline_sync_worker):
    """同步即绑定（#3315）：任务跑完后绑定表出现落点行，审计行带 ledger_id。"""
    from app.core.database import user_session
    from app.models.mcp_account_link import McpAccountLink
    from app.models.mcp_sync_audit import McpSyncAudit

    _stub_sync_upstream(
        monkeypatch,
        {'queryStockPosition': json.dumps({'totalAsset': '1000', 'holdings': []})},
    )
    resp = client.post(
        '/api/mcp/connections/tzzb/sync/',
        json={
            'accounts': [{'group': 'fund_key', 'id': '80381665'}],
            'ledger_id': sync_ledger,
        },
    )
    assert resp.status_code == 202
    assert _status_of(client, 'tzzb', resp.get_json()['data']['task_id'])['status'] == 'success'
    with user_session() as session:
        link = (
            session.query(McpAccountLink)
            .filter_by(user_id=1, provider='tzzb', account_group='fund_key', upstream_account_id='80381665')
            .one()
        )
        assert link.ledger_id == sync_ledger
        assert link.authority == 'upstream'  # 证券账户默认上游为准
        row = session.query(McpSyncAudit).order_by(McpSyncAudit.id.desc()).first()
        assert row is not None
        assert row.ledger_id == sync_ledger


def test_sync_rejects_foreign_ledger(client, tzzb_sync_key, db):
    """落点账本不属于当前家庭 = 422（防跨家庭指认）。"""
    from app.domains.families.models import Family
    from app.domains.ledgers.models import Ledger

    db.add(Family(id=99, name='别家'))
    db.add(Ledger(id=991, name='别家账本', ledger_type='stock', family_id=99))
    db.commit()

    resp = client.post(
        '/api/mcp/connections/tzzb/sync/',
        json={
            'accounts': [{'group': 'fund_key', 'id': '80381665'}],
            'ledger_id': 991,
        },
    )
    assert resp.status_code == 422
    assert '不属于当前家庭' in resp.get_json()['message']


def test_list_links_shows_binding_with_ledger_name(client, tzzb_sync_key, sync_ledger, db):
    """绑定列表：上游账户 → 账本名（抽屉要画两列，光有 id 用户认不出）。

    对账结论可疑时，用户第一个动作就是来这里看「是不是绑错账本了」，
    所以组标签与账本名必须由后端给全，前端不维护映射。
    """
    from app.core.database import user_session
    from app.models.mcp_account_link import McpAccountLink

    with user_session() as session:
        session.add(
            McpAccountLink(
                user_id=1,
                provider='tzzb',
                account_group='fund_key',
                upstream_account_id='80381665',
                ledger_id=sync_ledger,
                authority='upstream',
            )
        )
        # 必须提交：不提交的话请求 teardown 会回滚掉，列表读到空——
        # 那样这条断言「0 == 0」永远成立，等于没测（解绑那条就吃过这个亏）。
        session.commit()

    resp = client.get('/api/mcp/connections/tzzb/links/')

    assert resp.status_code == 200
    links = resp.get_json()['data']['links']
    assert len(links) == 1
    assert links[0]['group'] == 'fund_key'
    assert links[0]['group_label'] == '证券账户'
    assert links[0]['upstream_account_id'] == '80381665'
    assert links[0]['ledger_id'] == sync_ledger
    assert links[0]['ledger_name'] == '同步落点测试账本'
    assert links[0]['authority'] == 'upstream'


def test_bind_link_creates_and_rebinds(client, tzzb_sync_key, sync_ledger, db):
    """显式绑定入口：不怕「先有绑定才能对账」——没有绑定也能建，且同键再提交即换绑。"""
    from app.domains.ledgers.models import Ledger

    other = Ledger(name='换绑目标账本', ledger_type='stock', family_id=1)
    db.add(other)
    db.commit()
    other_id = other.id

    resp = client.post(
        '/api/mcp/connections/tzzb/links/',
        json={
            'group': 'fund_key',
            'upstream_account_id': '80381665',
            'ledger_id': sync_ledger,
        },
    )
    assert resp.status_code == 200
    created = resp.get_json()['data']
    assert created['ledger_id'] == sync_ledger
    assert created['ledger_name'] == '同步落点测试账本'
    assert created['authority'] == 'upstream'

    rebind = client.post(
        '/api/mcp/connections/tzzb/links/',
        json={
            'group': 'fund_key',
            'upstream_account_id': '80381665',
            'ledger_id': other_id,
        },
    )
    assert rebind.status_code == 200
    links = client.get('/api/mcp/connections/tzzb/links/').get_json()['data']['links']
    assert [(row['upstream_account_id'], row['ledger_id'], row['ledger_name']) for row in links] == [
        ('80381665', other_id, '换绑目标账本')
    ]


def test_bind_link_rejects_foreign_ledger(client, tzzb_sync_key, sync_ledger, db):
    """落点校验照旧：不存在的账本 422（不写绑定），不泄露账本存在性。"""
    for ledger_id in (999999, 0):
        resp = client.post(
            '/api/mcp/connections/tzzb/links/',
            json={
                'group': 'fund_key',
                'upstream_account_id': '80381665',
                'ledger_id': ledger_id,
            },
        )
        assert resp.status_code == 422
    links = client.get('/api/mcp/connections/tzzb/links/').get_json()['data']['links']
    assert links == []


def test_unbind_is_idempotent(client, tzzb_sync_key, sync_ledger, db):
    """解绑幂等：存在则删，不存在也 200。"""
    from app.core.database import user_session
    from app.models.mcp_account_link import McpAccountLink

    with user_session() as session:
        session.add(
            McpAccountLink(
                user_id=1,
                provider='tzzb',
                account_group='fund_key',
                upstream_account_id='80381665',
                ledger_id=sync_ledger,
                authority='upstream',
            )
        )
        # 必须提交，否则请求 teardown 会把这条回滚掉，下面「删完 count==0」就成了
        # 恒真的空断言（本用例此前正是这么假绿的）。
        session.commit()

    with user_session() as session:
        assert session.query(McpAccountLink).filter_by(user_id=1, provider='tzzb').count() == 1

    resp = client.delete('/api/mcp/connections/tzzb/links/fund_key/80381665/')
    assert resp.status_code == 200
    with user_session() as session:
        assert (
            session.query(McpAccountLink).filter_by(user_id=1, provider='tzzb', upstream_account_id='80381665').count()
            == 0
        )
    resp = client.delete('/api/mcp/connections/tzzb/links/fund_key/80381665/')
    assert resp.status_code == 200


# ── 流水预览 / 落库（#3326）─────────────────────────────────────────────
# 判据不是「返回 200」，而是：①预览**不写库**；②落库**真的写进去了**且重跑幂等；
# ③账本归属被拒（预览行是客户端回传的，不校验就能往别人账本塞数据）。


def _flow_row(ledger_id: int, **over) -> dict:
    row = {
        'trade_date': '2026-11-20',
        'type': 'etf',
        'symbol': 'SZ159316',
        'name': '创新药E',
        'op_type': 'buy',
        'quantity': 3500.0,
        'price': 0.96,
        'amount': 3360.0,
        'fee': 0.4,
        'account_name': '股票账户',
        'ledger_id': ledger_id,
        'import_hash': 'abcdef0123456789abcdef0123456789',
        'source': 'ths_stock',
        'is_duplicate': False,
        'error': None,
    }
    row.update(over)
    return row


def test_flow_detail_refresh_requires_ttfund_and_trade_id(client):
    resp = client.post('/api/mcp/connections/tzzb/flows/detail/refresh/', json={'trade': {'tradeId': 'x'}})
    assert resp.status_code == 422
    resp = client.post('/api/mcp/connections/ttfund/flows/detail/refresh/', json={'trade': {'tradeType': 'fund'}})
    assert resp.status_code == 422
    assert '交易号' in resp.get_json()['message']


def test_flow_detail_refresh_success_and_business_failure(client, db, monkeypatch):
    from app.domains.mcp import flow_views

    detail = {'tradeId': 'rt1', 'confirmVol': '3.00'}

    class _Connector:
        provider = 'ttfund'

        def __init__(self):
            self.fail = False

        def invoke(self, user_id, skill_id, action, *, fields=None):
            if self.fail:
                return {'firstError': '天天基金查询太频繁，请稍后重试'}
            return {'trade_detail_result': dict(detail)}

    connector = _Connector()
    monkeypatch.setattr(flow_views, 'get_connector', lambda provider: connector)

    url = '/api/mcp/connections/ttfund/flows/detail/refresh/'
    resp = client.post(url, json={'trade': {'tradeId': 'rt1', 'tradeType': 'fund'}})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()['data']['detail']['confirmVol'] == '3.00'

    connector.fail = True
    resp = client.post(url, json={'trade': {'tradeId': 'rt2', 'tradeType': 'fund'}})
    assert resp.status_code == 200
    assert resp.get_json()['data']['detail'] is None
    assert '太频繁' in resp.get_json()['data']['error']


def test_flow_preview_requires_connection(client, sync_ledger):
    resp = client.post(
        '/api/mcp/connections/tzzb/flows/preview/',
        json={'account': {'group': 'fund_key', 'id': '80381665'}, 'ledger_id': sync_ledger},
    )
    assert resp.status_code == 422
    assert 'Token' in resp.get_json()['message']


def test_flow_preview_returns_rows_and_writes_nothing(client, tzzb_sync_key, sync_ledger, db, monkeypatch):
    from app.domains.transactions.models import Transaction
    from app.services.importer import mcp_flow

    stock = {
        'page': 1,
        'count': 200,
        'maxPage': 1,
        'list': [
            {
                'stockCode': '159316',
                'stockName': '创新药E',
                'entryPrice': '0.9600',
                'entryCount': '3500',
                'entryMoney': '3360.0000',
                'entryDate': '2026-11-20',
                'opName': '买入',
                'feeTotal': '0.4000',
            }
        ],
    }
    _stub_sync_upstream(monkeypatch, {mcp_flow.MONEY_TOOL: json.dumps(stock)})

    resp = client.post(
        '/api/mcp/connections/tzzb/flows/preview/',
        json={
            'account': {'group': 'fund_key', 'id': '80381665'},
            'account_name': '股票账户',
            'ledger_id': sync_ledger,
            'start': '2026-11-01',
            'end': '2026-11-29',
        },
    )
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['mode'] == 'history'
    assert data['counts'] == {'total': 1, 'new': 1, 'duplicate': 0, 'error': 0}
    assert data['rows'][0]['op_type'] == 'buy'
    assert data['rows'][0]['import_hash']
    # 预览是只读的
    assert db.query(Transaction).filter(Transaction.ledger_id == sync_ledger).count() == 0


def test_flow_preview_rejects_foreign_ledger(client, tzzb_sync_key, db):
    from app.domains.ledgers.models import Ledger

    db.add(Ledger(id=991, name='别家账本', ledger_type='stock', family_id=99))
    db.commit()

    resp = client.post(
        '/api/mcp/connections/tzzb/flows/preview/',
        json={'account': {'group': 'fund_key', 'id': '80381665'}, 'ledger_id': 991},
    )
    assert resp.status_code == 422
    assert '账本' in resp.get_json()['message']


def test_flow_commit_writes_rows_and_is_idempotent(client, tzzb_sync_key, sync_ledger, db, monkeypatch):
    from app.domains.transactions.models import Transaction

    monkeypatch.setattr('app.services.importer.import_entry.trigger_catalog_backfill_async', lambda *a, **k: False)
    monkeypatch.setattr('app.services.importer.import_entry.trigger_industry_map_backfill_async', lambda *a, **k: False)
    row = _flow_row(sync_ledger)

    resp = client.post('/api/mcp/connections/tzzb/flows/commit/', json={'rows': [row]})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()['data']['imported'] == 1

    db.expire_all()
    txn = db.query(Transaction).filter(Transaction.ledger_id == sync_ledger).one()
    assert (txn.quantity, txn.price, txn.amount, txn.fee) == (35000000, 9600, 336000, 40)
    assert txn.source == 'ths_stock'  # 复用同花顺导入来源（枚举冻结，见 mcp_flow 模块注释）

    again = client.post('/api/mcp/connections/tzzb/flows/commit/', json={'rows': [row]})
    assert again.status_code == 200
    assert again.get_json()['data']['imported'] == 0
    assert again.get_json()['data']['skipped'] == 1


def test_flow_commit_rejects_foreign_ledger(client, tzzb_sync_key, db):
    """预览行是客户端回传的：不校验归属就等于允许往别人账本塞流水。"""
    from app.domains.ledgers.models import Ledger
    from app.domains.transactions.models import Transaction

    db.add(Ledger(id=991, name='别家账本', ledger_type='stock', family_id=99))
    db.commit()

    resp = client.post('/api/mcp/connections/tzzb/flows/commit/', json={'rows': [_flow_row(991)]})
    assert resp.status_code == 422
    assert '账本' in resp.get_json()['message']
    assert db.query(Transaction).count() == 0


def test_flow_commit_rejects_row_without_ledger(client, tzzb_sync_key, db):
    resp = client.post('/api/mcp/connections/tzzb/flows/commit/', json={'rows': [_flow_row(0)]})
    assert resp.status_code == 422


def test_ledger_flow_options_flips_after_ledger_has_data(client, tzzb_sync_key, sync_ledger, db):
    """导入方式策略由账本真实状态决定：空账本默认期初建仓，有数据后只剩历史流水。"""
    from app.domains.transactions.models import Transaction

    resp = client.get(f'/api/mcp/ledgers/{sync_ledger}/flow-options/')
    assert resp.status_code == 200
    empty = resp.get_json()['data']
    assert empty['ledger'] == {'id': sync_ledger, 'name': '同步落点测试账本'}
    assert empty['ledger_empty'] is True
    assert empty['default_mode'] == 'opening'
    assert empty['modes'] == ['opening', 'history']

    db.add(
        Transaction(
            ledger_id=sync_ledger,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=None,
            confirm_date=date(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()

    non_empty = client.get(f'/api/mcp/ledgers/{sync_ledger}/flow-options/').get_json()['data']
    assert non_empty['ledger_empty'] is False
    assert non_empty['default_mode'] == 'history'
    assert non_empty['modes'] == ['history']


def test_ledger_flow_options_404_for_missing_ledger(client, sync_ledger):
    resp = client.get('/api/mcp/ledgers/999999/flow-options/')
    assert resp.status_code == 404


def test_flow_preview_rejects_opening_on_non_empty_ledger(client, tzzb_sync_key, sync_ledger, db):
    """硬闸在 API 层同样生效：非空账本的期初建仓预览直接 422，不触上游。"""
    from app.domains.transactions.models import Transaction

    db.add(
        Transaction(
            ledger_id=sync_ledger,
            family_id=1,
            symbol='SZ159316',
            asset_type='etf',
            txn_type='buy',
            trade_date=None,
            confirm_date=date(2026, 11, 20),
            quantity=35000000,
            price=9600,
            amount=336000,
        )
    )
    db.commit()

    resp = client.post(
        '/api/mcp/connections/tzzb/flows/preview/',
        json={
            'account': {'group': 'fund_key', 'id': '80381665'},
            'ledger_id': sync_ledger,
            'mode': 'opening',
        },
    )
    assert resp.status_code == 422
    assert '期初建仓' in resp.get_json()['message']


# ── 账本详情页的同步概况（D140）──
def test_ledger_sync_overview_is_empty_state_when_unbound(client, sync_ledger):
    """未绑定是正常空态（200 + bound=false）：页面据此不渲染同步区块，而不是报错。"""
    resp = client.get(f'/api/mcp/ledgers/{sync_ledger}/sync/')

    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['bound'] is False
    assert data['link'] is None
    assert data['statement'] is None
    assert data['capabilities'] == []


def test_ledger_sync_overview_exposes_statement_and_capabilities(
    client, tzzb_sync_key, sync_ledger, monkeypatch, inline_sync_worker
):
    """同步一次后账本页能读到：绑定、上游声明（总资产/可用资金）与能力矩阵。"""
    _stub_sync_upstream(
        monkeypatch,
        {
            'queryStockPosition': json.dumps(
                {
                    'totalAsset': '1000',
                    'totalMarketValue': '900',
                    'availableFunds': '100',
                    'totalLiability': '0',
                    'holdings': [
                        {'stockCode': '159316', 'stockName': '创新药E', 'marketValue': '900', 'holdQuantity': '900'}
                    ],
                }
            )
        },
    )
    created = client.post(
        '/api/mcp/connections/tzzb/sync/',
        json={'accounts': [{'group': 'fund_key', 'id': '80381665'}], 'ledger_id': sync_ledger},
    )
    assert _status_of(client, 'tzzb', created.get_json()['data']['task_id'])['status'] == 'success'

    resp = client.get(f'/api/mcp/ledgers/{sync_ledger}/sync/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['bound'] is True
    assert data['link']['upstream_account_id'] == '80381665'
    assert data['group_label'] == '证券账户'
    assert data['statement']['total_asset'] == 1000.0
    assert data['statement']['available_funds'] == 100.0
    # 上游市值 900 − 本地 0（该账本无持仓）⇒ 差额 900
    assert data['statement']['diff_market_value'] == 900.0
    # as_of 来自审计行（上游返回被接收的时刻），不是页面自己编的「刚刚」
    assert data['statement']['as_of'] is not None
    assert data['statement']['confidence'] == 'low'
    assert 'last_reconcile_at' not in data
    assert [item['key'] for item in data['capabilities']] == [
        'position',
        'flows',
        'statement',
        'pnl',
        'cleared',
    ]


def test_ledger_sync_overview_404_for_foreign_or_missing_ledger(client, db):
    """越权与不存在一律 404：不能返回「未绑定」空态让用户以为换个账本就能看。"""
    from app.domains.ledgers.models import Ledger

    db.add(Ledger(id=992, name='别家账本2', ledger_type='stock', family_id=99))
    db.commit()

    assert client.get('/api/mcp/ledgers/992/sync/').status_code == 404
    assert client.get('/api/mcp/ledgers/99999/sync/').status_code == 404
