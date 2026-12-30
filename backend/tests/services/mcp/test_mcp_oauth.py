# -*- coding: utf-8 -*-
"""浏览器授权编排回归（S5b）。

红线用例：

- state 一次性：第二次回调必须拒绝（否则授权码可被重放）；
- PKCE verifier 必须真的送进 token 交换，且库里只存密文；
- state 绑定发起用户，回调落库归属不能被回调方指定；
- DCR 的 client_id 落库持久化：重启（新进程/新缓存）后读库复用同一 id。
"""

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.fernet import Fernet
from loguru import logger

from app.core.database import user_session
from app.domains.users.models import User
from app.models.mcp_oauth_state import McpOAuthState
from app.models.user_mcp_credential import UserMcpCredential
from app.services.mcp import oauth
from app.services.mcp.errors import McpAuthError
from app.services.mcp.oauth_client_store import read_client_id
from app.services.mcp.user_credentials import decrypt_payload, encrypt_payload, load_credential

BROWSER_A = 'browser-a-' + 'a' * 32
BROWSER_B = 'browser-b-' + 'b' * 32


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')
    monkeypatch.delenv('MCP_TZZB_CLIENT_ID', raising=False)
    monkeypatch.delenv('MCP_QIEMAN_CLIENT_ID', raising=False)
    monkeypatch.setenv('MCP_OAUTH_REDIRECT_URI', 'http://127.0.0.1:5000/api/mcp/oauth/callback/')


@pytest.fixture
def fake_upstream(monkeypatch):
    """上游 POST 打桩：DCR / token / revoke 分开计数。"""
    calls = []

    def fake_post(url, data, as_json=False):
        calls.append((url, dict(data), as_json))
        if url.endswith('/register'):
            return {'client_id': 'dcr-client-123'}
        if url.endswith('/token'):
            return {
                'access_token': 'fresh-access-token',
                'refresh_token': 'fresh-refresh-token',
                'expires_in': 3600,
                'token_type': 'Bearer',
            }
        if url.endswith('/revoke'):
            return {}
        raise AssertionError(f'未预期的上游地址：{url}')

    monkeypatch.setattr(oauth, '_http_post', fake_post)
    return calls


@pytest.fixture
def two_users(db):
    rows = []
    for name in ('oauth-a', 'oauth-b'):
        user = User(username=name, family_id=1)
        db.add(user)
        db.flush()
        rows.append(user.id)
    db.commit()
    return rows


def test_begin_qieman_uses_partner_gateway_and_business_scope(keys, fake_upstream, two_users):
    """且慢 OAuth：端点来自实测元数据（#3304），scope 取 level2（自选同步的消费者）。

    2026-12-23 真机实测两档工具面：`level1`=71（纯公开数据），`level2`=86（多出 15 个
    用户账户工具）。升档的唯一消费者是自选同步（`services/watchlist/watchlist_sync.py` 调
    `GetUserFollowProductCodes`）——没有消费者之前不得申请账户权限。

    两侧边界都钉住：不申请 `level3`（只多私募研究 6），也不**回退**到 `level1`
    （回退会让自选同步在上游 403）。
    """
    user_id, _ = two_users
    result = oauth.begin('qieman', user_id)
    parsed = urlparse(result['authorization_url'])

    assert parsed.netloc == 'stargate-partner.yingmi.com'
    assert parsed.path == '/oauth/authorize'
    params = parse_qs(parsed.query)
    assert params['scope'] == ['oapqieman:level2 offline_access']
    assert 'oapqieman:level1' not in params['scope'][0], '自选同步需要账户档，回退会让上游 403'
    assert 'oapqieman:level3' not in params['scope'][0]
    assert params['client_id'] == ['dcr-client-123']
    assert params['code_challenge_method'] == ['S256']
    assert params['resource'] == ['https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman']


def test_qieman_token_requests_carry_same_resource_indicator(keys, fake_upstream, two_users):
    """RFC 8707 回归：且慢 authorize / code 换 token / refresh 必须指向同一资源。

    上游强制要求 authorize 携带 resource（缺则 invalid_target），token 端点
    同 RFC 也按资源限定 audience；只修 authorize 会在换 token 时再次失败。
    """
    user_id, _ = two_users
    resource = 'https://stargate-partner.yingmi.com/mcp/v2/oauth/qieman'

    result = oauth.begin('qieman', user_id)
    assert parse_qs(urlparse(result['authorization_url']).query)['resource'] == [resource]
    oauth.callback('qieman', result['state'], 'auth-code')
    oauth.refresh('qieman', user_id)

    token_calls = [data for url, data, _as_json in fake_upstream if url.endswith('/token')]
    assert len(token_calls) == 2
    assert all(data['resource'] == resource for data in token_calls)
    # DCR 不属于 RFC 8707 登记的参数位置，注册请求不能凭空多出 resource。
    registrations = [data for url, data, _as_json in fake_upstream if url.endswith('/register')]
    assert all('resource' not in data for data in registrations)


def test_begin_builds_s256_url_and_stores_encrypted_verifier(keys, fake_upstream, two_users):
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    params = parse_qs(urlparse(result['authorization_url']).query)

    assert params['response_type'] == ['code']
    assert params['client_id'] == ['dcr-client-123']
    assert params['code_challenge_method'] == ['S256']
    assert params['scope'] == ['tools.read']
    assert params['state'] == [result['state']]

    with user_session() as session:
        row = session.query(McpOAuthState).filter_by(state=result['state']).one()
        assert row.user_id == user_id
        assert row.used_at is None
        assert 'verifier' not in row.verifier_cipher  # 存的是密文
        verifier = decrypt_payload(row.verifier_cipher, row.key_version)['verifier']
        assert verifier  # challenge 由它派生，下面回调用例还会核对


def test_callback_consumes_state_once_and_sends_pkce_verifier(keys, fake_upstream, two_users):
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    with user_session() as session:
        row = session.query(McpOAuthState).filter_by(state=result['state']).one()
        verifier = decrypt_payload(row.verifier_cipher, row.key_version)['verifier']

    assert oauth.callback('tzzb', result['state'], 'auth-code-1') == user_id

    token_calls = [(data, as_json) for url, data, as_json in fake_upstream if url.endswith('/token')]
    assert len(token_calls) == 1
    # token 端点按 RFC 6749 必须 form 编码，与 DCR 的 JSON 相反。
    assert token_calls[0][1] is False
    assert token_calls[0][0]['grant_type'] == 'authorization_code'
    assert token_calls[0][0]['code_verifier'] == verifier
    assert token_calls[0][0]['code'] == 'auth-code-1'

    cred = load_credential(user_id, 'tzzb')
    assert cred.token == 'fresh-access-token'
    assert cred.refresh_token == 'fresh-refresh-token'

    # 变异探针：同一 state 再回调一次必须失败（重放防护）
    with pytest.raises(McpAuthError):
        oauth.callback('tzzb', result['state'], 'auth-code-2')


def test_browser_binding_rejects_foreign_browser_without_burning_state(keys, fake_upstream, two_users):
    """account-linking CSRF 回归：攻击者的 state 在受害者浏览器回调必须失败。

    失败还不能烧掉 state——否则攻击者拿别人的 state 乱点一次就能让真正发起者
    的回调作废，把越权问题变成拒绝服务。
    """
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id, browser_token=BROWSER_A)

    with pytest.raises(McpAuthError) as exc:
        oauth.callback('tzzb', result['state'], 'auth-code', browser_token=BROWSER_B)
    assert '浏览器' in str(exc.value)
    assert load_credential(user_id, 'tzzb') is None

    assert oauth.callback('tzzb', result['state'], 'auth-code', browser_token=BROWSER_A) == user_id
    assert load_credential(user_id, 'tzzb').token == 'fresh-access-token'


def test_browser_binding_rejects_missing_cookie_without_burning_state(keys, fake_upstream, two_users):
    """回调没带绑定 cookie（跨浏览器/隐私模式）必须拒绝，且 state 仍可用。"""
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id, browser_token=BROWSER_A)

    with pytest.raises(McpAuthError):
        oauth.callback('tzzb', result['state'], 'auth-code')

    assert load_credential(user_id, 'tzzb') is None
    assert oauth.callback('tzzb', result['state'], 'auth-code', browser_token=BROWSER_A) == user_id


def test_browser_token_is_only_stored_as_hash(keys, fake_upstream, two_users):
    """绑定因子不能明文进库：拿到 DB 的人也不能反推出浏览器 cookie。"""
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id, browser_token=BROWSER_A)

    with user_session() as session:
        row = session.query(McpOAuthState).filter_by(state=result['state']).one()
        payload = decrypt_payload(row.verifier_cipher, row.key_version)

    assert payload['browser_hash'] == oauth.browser_binding_hash(BROWSER_A)
    assert BROWSER_A not in payload.values()


def test_expired_state_is_rejected(keys, fake_upstream, two_users):
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    with user_session() as session:
        row = session.query(McpOAuthState).filter_by(state=result['state']).one()
        row.expires_at = oauth._now_naive() - timedelta(seconds=1)
        session.commit()

    with pytest.raises(McpAuthError):
        oauth.callback('tzzb', result['state'], 'auth-code')

    assert load_credential(user_id, 'tzzb') is None


def test_state_is_bound_to_provider(keys, fake_upstream, two_users, monkeypatch):
    """state 与 provider 绑定：拿同一 state 换另一家服务的 token 必须失败。"""
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    other = oauth.PROVIDERS['tzzb']
    monkeypatch.setitem(oauth.PROVIDERS, 'tzzb-clone', other)
    with pytest.raises(McpAuthError):
        oauth.callback('tzzb-clone', result['state'], 'auth-code')


def test_dcr_registers_once(keys, fake_upstream, two_users):
    user_id, _ = two_users
    oauth.begin('tzzb', user_id)
    oauth.begin('tzzb', user_id)

    registrations = [(data, as_json) for url, data, as_json in fake_upstream if url.endswith('/register')]
    assert len(registrations) == 1
    # DCR 按 RFC 7591 必须发 JSON body（真机实证：form 编码被同花顺 400）。
    assert registrations[0][1] is True
    assert registrations[0][0]['token_endpoint_auth_method'] == 'none'
    # 注册结果落库（持久化）：重启后同一 provider 不再注册（红线见 oauth_client_store 测试）。
    assert read_client_id('tzzb') == 'dcr-client-123'


def test_refresh_replaces_access_token(keys, fake_upstream, two_users):
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    oauth.callback('tzzb', result['state'], 'auth-code')

    oauth.refresh('tzzb', user_id)
    refresh_calls = [
        data
        for url, data, _as_json in fake_upstream
        if url.endswith('/token') and data['grant_type'] == 'refresh_token'
    ]
    assert len(refresh_calls) == 1
    assert refresh_calls[0]['refresh_token'] == 'fresh-refresh-token'
    assert load_credential(user_id, 'tzzb').token == 'fresh-access-token'


def test_revoke_deletes_local_credential(keys, fake_upstream, two_users):
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    oauth.callback('tzzb', result['state'], 'auth-code')

    oauth.revoke('tzzb', user_id)

    assert load_credential(user_id, 'tzzb') is None
    assert any(url.endswith('/revoke') for url, _data, _as_json in fake_upstream)


def test_unknown_provider_never_builds_url(keys, fake_upstream, two_users):
    with pytest.raises(ValueError):
        oauth.begin('evil.example.com', two_users[0])
    assert fake_upstream == []


def test_expired_credential_can_still_refresh(keys, fake_upstream, two_users):
    """死锁回归：access_token 过期后 refresh_token 仍可读、可刷新。

    load_credential 默认对过期凭据抛错（resolve_token 链路的拦截口径），
    但 refresh 编排必须以 allow_expired=True 读取——否则过期凭据永远
    拿不到 refresh_token，只能重连（实测同花顺 access_token 仅 5 分钟寿命，
    过期是常态而非例外）。
    """
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    oauth.callback('tzzb', result['state'], 'auth-code')

    with user_session() as session:
        row = session.query(UserMcpCredential).filter_by(user_id=user_id, provider='tzzb').one()
        row.expires_at = oauth._now_naive() - timedelta(seconds=1)
        session.commit()

    with pytest.raises(McpAuthError):
        load_credential(user_id, 'tzzb')  # 默认口径维持拦截

    oauth.refresh('tzzb', user_id)
    cred = load_credential(user_id, 'tzzb')
    assert cred is not None
    assert cred.token == 'fresh-access-token'


def test_expired_credential_can_still_revoke(keys, fake_upstream, two_users):
    """断开回归：授权过期的连接必须能断开（真机 500 复现）。

    revoke 的意图是「上游撤销失败不阻断本地删除」，但 load_credential 默认
    对过期凭据抛 McpAuthError，发生在撤销 try 块之外 ⇒ 断开按钮 500。
    过期恰恰是最需要断开的时刻（先断开才能重连），与刷新编排同款理由。
    """
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    oauth.callback('tzzb', result['state'], 'auth-code')

    with user_session() as session:
        row = session.query(UserMcpCredential).filter_by(user_id=user_id, provider='tzzb').one()
        row.expires_at = oauth._now_naive() - timedelta(seconds=1)
        session.commit()

    oauth.revoke('tzzb', user_id)  # 修复前：此处抛 McpAuthError

    assert load_credential(user_id, 'tzzb', allow_expired=True) is None
    assert any(url.endswith('/revoke') for url, _data, _as_json in fake_upstream)


# --- 2026-12-10 真机事故回归：跨源回调 + 报错不掩盖真因 ---------------------


def test_redirect_uri_picked_by_access_origin(keys, fake_upstream, two_users, monkeypatch):
    """回调地址必须与用户当前访问地址同源，否则绑定 Cookie 丢在跨源回跳上。

    事故现场：前端 8848、回调写死 8000，浏览器把 Cookie 存在 localhost，
    回调落到 127.0.0.1 —— 两次请求不同 host，Cookie 不随行，绑定校验必失败。
    """
    monkeypatch.setenv(
        'MCP_OAUTH_REDIRECT_URIS',
        'http://127.0.0.1:8000/api/mcp/oauth/callback/,http://localhost:8848/api/mcp/oauth/callback/',
    )
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id, origin='http://localhost:8848')
    params = parse_qs(urlparse(result['authorization_url']).query)
    # 与第一条不同：证明是按 origin 选的，不是永远取第一条（变异探针）
    assert params['redirect_uri'] == ['http://localhost:8848/api/mcp/oauth/callback/']

    # 默认（无 origin）仍取第一条，服务直调 / 旧调用点行为不变
    fallback = oauth.begin('tzzb', user_id)
    assert parse_qs(urlparse(fallback['authorization_url']).query)['redirect_uri'] == [
        'http://127.0.0.1:8000/api/mcp/oauth/callback/'
    ]


def test_redirect_uri_outside_whitelist_fails_before_leaving(keys, fake_upstream, two_users, monkeypatch):
    """白名单外不跳授权页：把失败推迟到用户走完授权才炸，是最贵的失败。"""
    monkeypatch.setenv('MCP_OAUTH_REDIRECT_URIS', 'http://localhost:8848/api/mcp/oauth/callback/')
    user_id, _ = two_users
    with pytest.raises(McpAuthError) as exc:
        oauth.begin('tzzb', user_id, origin='https://evil.example.com')

    assert '白名单' in exc.value.user_message
    assert 'evil.example.com' in exc.value.user_message
    # 不产生 state，也不打 token 端点
    assert not [url for url, _data, _as_json in fake_upstream if url.endswith('/token')]
    with user_session() as session:
        assert session.query(McpOAuthState).count() == 0


def test_callback_uses_redirect_uri_frozen_in_state(keys, fake_upstream, two_users, monkeypatch):
    """换 token 的 redirect_uri 取发起时那条，不按「当前配置」重算。

    RFC 6749 §4.1.3 要求 token 请求与 authorize 的 redirect_uri 一致；
    配置改过之后重算会让存量 state 全部 invalid_grant。
    """
    monkeypatch.setenv('MCP_OAUTH_REDIRECT_URIS', 'http://localhost:8848/api/mcp/oauth/callback/')
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id, origin='http://localhost:8848')

    monkeypatch.setenv('MCP_OAUTH_REDIRECT_URIS', 'https://prod.example.com/api/mcp/oauth/callback/')
    oauth.callback('tzzb', result['state'], 'auth-code')

    token_call = next(data for url, data, _as_json in fake_upstream if url.endswith('/token'))
    assert token_call['redirect_uri'] == 'http://localhost:8848/api/mcp/oauth/callback/'


def test_missing_browser_cookie_reports_real_reason(keys, fake_upstream, two_users):
    """报错必须说真因：回调没带绑定 Cookie 时，文案要指向「地址不同源」。

    修复前：所有 OAuth 失败都被压成「oauth 授权已失效，请更新 Token」，
    用户既没有 Token 可更新，也不知道该改什么（2026-12-10 事故）。
    """
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id, browser_token=BROWSER_A)

    with pytest.raises(McpAuthError) as exc:
        oauth.callback('tzzb', result['state'], 'auth-code')

    message = exc.value.user_message
    assert 'Cookie' in message
    assert '地址' in message
    # 变异探针：把 _consume_state 里传的 message 去掉（回落模板）本断言必红
    assert '请更新 Token' not in message
    assert load_credential(user_id, 'tzzb') is None


def test_upstream_error_code_surfaces_to_user(monkeypatch):
    """上游 4xx 的 error / error_description 必须进用户文案与 detail。

    修复前只记「HTTP 400」并把文案写死，invalid_grant / invalid_client
    在界面上长得一模一样，真因永久丢失。
    """

    class _Resp:
        status_code = 400

        def json(self):
            return {'error': 'invalid_grant', 'error_description': 'refresh token expired'}

    monkeypatch.setattr(oauth.requests, 'post', lambda *a, **k: _Resp())
    with pytest.raises(McpAuthError) as exc:
        oauth._http_post('https://tzzb.10jqka.com.cn/oauth2/token', {}, as_json=False)

    assert 'invalid_grant' in exc.value.user_message
    assert '请重新发起授权' in exc.value.user_message
    assert exc.value.http_status == 400
    assert 'refresh token expired' in exc.value.detail


def test_revoke_survives_upstream_network_error(keys, fake_upstream, two_users, monkeypatch):
    """上游撤销抖动不能被当成「解绑失败」：本地凭据必须删掉。

    修复前只捕获 McpAuthError，revoke 端点超时/5xx 会冒成 500，
    本地行还在 —— 用户以为已断开，重连拿到的还是旧授权。
    """
    user_id, _ = two_users
    result = oauth.begin('tzzb', user_id)
    oauth.callback('tzzb', result['state'], 'auth-code')

    monkeypatch.setattr(oauth, '_http_post', lambda *a, **k: (_ for _ in ()).throw(OSError('reset')))
    oauth.revoke('tzzb', user_id)

    assert load_credential(user_id, 'tzzb', allow_expired=True) is None


def test_state_failure_branches_emit_distinguishable_logs(keys, fake_upstream, two_users):
    """每类 state 失败都要留下**能对得上号**的日志，且不许把完整 state 写进日志。

    为什么这条必须有：2026-12-10 真机事故里界面只吐一句「授权已失效，请更新
    Token」，真因（浏览器绑定 cookie 没随行）只能靠反查数据库才推出来。文案改成
    分分支之后，日志是唯一的现场证据——但它没有回归网，重构时静默删除也没人
    发现，下次事故照旧无从下手。

    判据不是「有日志」（那只要一行 generic warning 就绿），而是**每个分支各自
    对得上唯一关键词**、两种浏览器形态还能再分（没带 cookie vs 值不一致，修法
    不同）。state 只留前 8 位：日志会进 CI / 工单，全量 state 等于泄露一次授权票据。
    捕获用 loguru sink 而不是 caplog：本项目日志走 loguru，caplog 只挂 logging
    handler，断言会恒空（实测：日志已在 stderr 里，caplog.text 仍是空串）。
    """
    captured: list = []
    sink_id = logger.add(lambda message: captured.append(str(message)), level='WARNING')
    user_id, _ = two_users

    def text() -> str:
        return ''.join(captured)

    # ① 形态非法：超长（>100）与空串走同一分支
    captured.clear()
    with pytest.raises(McpAuthError):
        oauth._consume_state('tzzb', 'x' * 101)
    assert 'state 形态非法' in text()

    # ② 查不到 / 已被消费
    captured.clear()
    with pytest.raises(McpAuthError):
        oauth._consume_state('tzzb', 'Z' * 43)
    assert '不存在或已消费' in text()

    # ③ 超时（行在、used_at 为空、expires_at 已过）
    expired = oauth.begin('tzzb', user_id)
    with user_session() as session:
        row = session.query(McpOAuthState).filter_by(state=expired['state']).one()
        row.expires_at = oauth._now_naive() - timedelta(seconds=1)
        session.commit()
    captured.clear()
    with pytest.raises(McpAuthError):
        oauth._consume_state('tzzb', expired['state'])
    assert '已超时' in text()

    # ④ 密文可解但缺 verifier（密钥轮换/写入中断的形态）
    broken_state = 'broken-' + 'v' * 30
    with user_session() as session:
        session.add(
            McpOAuthState(
                state=broken_state,
                user_id=user_id,
                provider='tzzb',
                verifier_cipher=encrypt_payload({'browser_hash': 'x'}, oauth.current_version()),
                key_version=oauth.current_version(),
                expires_at=oauth._now_naive() + timedelta(minutes=5),
            )
        )
        session.commit()
    captured.clear()
    with pytest.raises(McpAuthError):
        oauth._consume_state('tzzb', broken_state)
    assert '缺 verifier' in text()

    # ⑤ 浏览器绑定失败：两种形态必须能分开（跨源没带 cookie / 换了浏览器）
    bound = oauth.begin('tzzb', user_id, browser_token=BROWSER_A)
    captured.clear()
    with pytest.raises(McpAuthError):
        oauth._consume_state('tzzb', bound['state'], BROWSER_B)
    assert '绑定不匹配' in text()
    assert 'has_cookie=True' in text()

    captured.clear()
    with pytest.raises(McpAuthError):
        oauth._consume_state('tzzb', bound['state'])
    assert '绑定不匹配' in text()
    assert 'has_cookie=False' in text()

    # ⑥ 脱敏 + 绑定失败不烧 state（两次失败后仍可用）
    assert bound['state'] not in text()
    assert oauth.callback('tzzb', bound['state'], 'auth-code', browser_token=BROWSER_A) == user_id
    logger.remove(sink_id)
