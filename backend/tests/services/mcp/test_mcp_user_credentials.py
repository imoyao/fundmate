# -*- coding: utf-8 -*-
"""用户私有 MCP 凭据层回归（S5a/S5b）。

三条红线各有专门用例：

1. **绝不回退系统 Token** —— 即便系统 Token 已配，用户没连也必须抛
   ``McpUserTokenMissing``（变异：把分支改成 ``return system_token`` 必红）；
2. **按 user_id 隔离** —— A 用户的凭据不能出现在 B 用户的读取结果里；
3. **明文不出模块** —— 库里只有密文，管理页列表与异常文案都不含 token。

同时覆盖两种连接方式：``oauth2``（浏览器跳转）与 ``static_token``（API Key）。
"""

from datetime import datetime

import pytest
from cryptography.fernet import Fernet

from app.core.database import user_session
from app.core.db_factory import user_session_factory
from app.domains.users.models import User
from app.models.user_mcp_credential import UserMcpCredential
from app.services.mcp.credentials import DataScope, resolve_token
from app.services.mcp.errors import McpAuthError, McpUserTokenMissing
from app.services.mcp.user_credentials import (
    AUTH_TYPES,
    CredentialCorrupt,
    CredentialKeyMissing,
    decrypt_payload,
    delete_credential,
    list_connections,
    load_credential,
    pkce_pair,
    save_cli_login_credential,
    save_oauth_token,
    save_static_token,
    validate_token_endpoint,
)


@pytest.fixture
def keys(monkeypatch):
    """两套 Fernet 密钥，供密钥轮换用例使用。"""
    v1 = Fernet.generate_key().decode('ascii')
    v2 = Fernet.generate_key().decode('ascii')
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', v1)
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')
    monkeypatch.delenv('MCP_CREDENTIAL_KEY_V2', raising=False)
    return v1, v2


@pytest.fixture
def two_users(db):
    """建两个 user 域用户（凭据隔离的判据需要两个真实 id）。"""
    rows = []
    for name in ('cred-a', 'cred-b'):
        user = User(username=name, family_id=1)
        db.add(user)
        db.flush()
        rows.append(user.id)
    db.commit()
    return rows


def test_auth_types_cover_browser_and_api_key():
    """浏览器 OAuth、用户粘贴 API Key 与 CLI 扫码登录必须同时 supported（契约用例）。"""
    assert set(AUTH_TYPES) == {'oauth2', 'static_token', 'cli_login'}


def test_static_token_roundtrip_without_plaintext(keys, two_users):
    user_id, _ = two_users
    # 运行时拼接：写成完整字面量会被 guard_no_hardcoded_secrets 当成真 Key（CI 会红）。
    api_key = 'sk-' + 'userprivate' + '123456'

    save_static_token(user_id, 'qieman', api_key)
    cred = load_credential(user_id, 'qieman')

    assert cred is not None
    assert cred.auth_type == 'static_token'
    assert cred.token == api_key
    assert cred.expires_at is None
    assert cred.refresh_token is None

    with user_session() as session:
        row = session.query(UserMcpCredential).filter_by(user_id=user_id, provider='qieman').one()
        assert api_key not in row.cipher_text  # 库里只有密文
    assert api_key not in repr(cred)  # dataclass repr 也不回显（禁止进日志）


def test_cross_user_isolation(keys, two_users):
    """A 存的 API Key 只能 A 读到；B 读返回 None，绝不取「最新一条」。"""
    user_a, user_b = two_users
    save_static_token(user_a, 'tzzb', 'alice-key')

    assert load_credential(user_b, 'tzzb') is None
    assert load_credential(user_a, 'tzzb').token == 'alice-key'

    with pytest.raises(McpUserTokenMissing):
        resolve_token('tzzb', DataScope.USER_PRIVATE, user_id=user_b)


def test_oauth_token_and_refresh_are_separately_encrypted(keys, two_users):
    """浏览器授权：access / refresh 分开加密，过期时间保留。"""
    user_id, _ = two_users
    save_oauth_token(
        user_id,
        'tzzb',
        access_token='access-abc',
        refresh_token='refresh-xyz',
        expires_in=3600,
        token_endpoint='https://tzzb.10jqka.com.cn/oauth2/token',
    )

    cred = load_credential(user_id, 'tzzb')
    assert cred.auth_type == 'oauth2'
    assert cred.token == 'access-abc'
    assert cred.refresh_token == 'refresh-xyz'
    assert cred.token_endpoint == 'https://tzzb.10jqka.com.cn/oauth2/token'
    assert cred.expires_at > datetime.now()

    with user_session() as session:
        row = session.query(UserMcpCredential).filter_by(user_id=user_id, provider='tzzb').one()
        assert row.key_version == 1
        assert 'access-abc' not in row.cipher_text
        assert 'refresh-xyz' not in row.refresh_cipher
        assert decrypt_payload(row.refresh_cipher, row.key_version)['refresh_token'] == 'refresh-xyz'


def test_expired_oauth_token_raises_auth_error(keys, two_users):
    """过期不静默当成有效 token（那是 401 反复重试的源头）。"""
    user_id, _ = two_users
    save_oauth_token(user_id, 'tzzb', access_token='expired', expires_in=-10)

    with pytest.raises(McpAuthError):
        load_credential(user_id, 'tzzb')


def test_key_rotation_keeps_old_rows_readable(keys, monkeypatch, two_users):
    """轮换只换写入密钥；旧行按自身 key_version 解密，不能强制用户重连。"""
    _, v2 = keys
    user_id, _ = two_users
    save_static_token(user_id, 'qieman', 'old-key-token')

    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '2')
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_V2', v2)

    assert load_credential(user_id, 'qieman').token == 'old-key-token'
    save_static_token(user_id, 'tzzb', 'new-key-token')
    assert load_credential(user_id, 'tzzb').token == 'new-key-token'

    with user_session() as session:
        versions = {
            row.provider: row.key_version for row in session.query(UserMcpCredential).filter_by(user_id=user_id).all()
        }
    assert versions == {'qieman': 1, 'tzzb': 2}


def test_missing_key_never_falls_back_to_plaintext(keys, monkeypatch, two_users):
    """缺密钥必须报错并把库原样留下——降级明文存储等于没加密。"""
    user_id, _ = two_users
    monkeypatch.delenv('MCP_CREDENTIAL_KEY', raising=False)

    with pytest.raises(CredentialKeyMissing):
        save_static_token(user_id, 'qieman', 'must-not-be-stored')

    with user_session() as session:
        assert session.query(UserMcpCredential).filter_by(user_id=user_id).count() == 0


def test_corrupt_cipher_raises_without_echoing_secret(keys, two_users):
    """密文损坏 / 密钥错时异常文案不得回显密文内容。"""
    user_id, _ = two_users
    save_static_token(user_id, 'qieman', 'secret-value')
    with user_session() as session:
        row = session.query(UserMcpCredential).filter_by(user_id=user_id).one()
        row.cipher_text = row.cipher_text[:-4] + 'AAAA'
        cipher = row.cipher_text
        session.commit()

    with pytest.raises(CredentialCorrupt) as excinfo:
        load_credential(user_id, 'qieman')
    assert cipher not in str(excinfo.value)
    assert 'secret-value' not in str(excinfo.value)


@pytest.mark.parametrize(
    'endpoint',
    [
        'http://tzzb.10jqka.com.cn/oauth2/token',
        'https://evil.example.com/token',
        'https://tzzb.10jqka.com.cn.evil.com/token',
    ],
)
def test_token_endpoint_ssrf_whitelist(keys, endpoint):
    """服务端元数据里的 endpoint 也受白名单约束，不接受用户自带 URL。"""
    with pytest.raises(ValueError):
        validate_token_endpoint(endpoint, 'tzzb')


def test_resolve_token_uses_user_api_key_not_system_token(keys, two_users, monkeypatch):
    """变异探针：系统 Token 已配好，用户私有能力仍必须取用户自己的 API Key。"""
    monkeypatch.setenv('QIEMAN_API_KEY', 'system-token-must-not-leak')
    user_id, _ = two_users
    save_static_token(user_id, 'qieman', 'alice-api-key')

    assert resolve_token('qieman', DataScope.USER_PRIVATE, user_id=user_id) == 'alice-api-key'


def test_resolve_token_without_connection_never_uses_system_token(keys, two_users, monkeypatch):
    """红线：用户没连 ⇒ 抛专属错误，错误文案不含系统 Token。"""
    monkeypatch.setenv('QIEMAN_API_KEY', 'system-token-must-not-leak')
    user_id, _ = two_users

    with pytest.raises(McpUserTokenMissing) as excinfo:
        resolve_token('qieman', DataScope.USER_PRIVATE, user_id=user_id)

    assert excinfo.value.kind == 'user_token_missing'
    assert 'system-token-must-not-leak' not in str(excinfo.value)
    assert 'system-token-must-not-leak' not in excinfo.value.user_message


def test_expired_message_points_at_the_action_the_user_can_actually_take(keys, two_users):
    """过期文案必须按认证方式给出**用户真能做的动作**。

    此前一律「请更新 Token」：浏览器授权 / 扫码登录的用户手里没有 Token 可更新，
    照着提示做只会更困惑（2026-12-19 反馈）。API Key 无过期概念（``expires_at``
    恒 None），故只有 oauth2 / cli_login 两种过期形态。
    """
    user_id, _ = two_users
    save_oauth_token(
        user_id,
        'qieman',
        access_token='expired-access',
        refresh_token=None,  # 无 refresh：过期即无解，只能重授权
        expires_in=-60,
        token_endpoint='https://stargate-partner.yingmi.com/oauth/token',
    )
    save_cli_login_credential(
        user_id,
        'ttfund',
        access_token='expired-cli-access',
        refresh_token=None,
        expires_in=-60,
    )

    with pytest.raises(McpAuthError) as oauth_exc:
        load_credential(user_id, 'qieman')
    assert '重新授权' in oauth_exc.value.user_message
    assert 'Token' not in oauth_exc.value.user_message

    with pytest.raises(McpAuthError) as cli_exc:
        load_credential(user_id, 'ttfund')
    assert '重新扫码' in cli_exc.value.user_message


def test_delete_and_list_never_expose_secret(keys, two_users):
    """断开即删行；列表只给可展示字段，不给密文 / token。

    ``has_refresh_token`` 必须是**布尔事实**而非密文投影：oauth2 带 refresh 才
    True，API Key 恒 False —— 前端靠它区分「过期可自愈」与「必须重授权」。
    """
    user_id, other = two_users
    save_static_token(user_id, 'qieman', 'secret-to-delete')
    save_oauth_token(
        user_id,
        'tzzb',
        access_token='access-to-delete',
        refresh_token='refresh-to-delete',
        expires_in=60,
    )

    listing = list_connections(user_id)
    assert {row['provider'] for row in listing} == {'qieman', 'tzzb'}
    by_provider = {row['provider']: row for row in listing}
    assert by_provider['tzzb']['has_refresh_token'] is True
    assert by_provider['qieman']['has_refresh_token'] is False
    assert all(
        'secret-to-delete' not in str(row)
        and 'access-to-delete' not in str(row)
        and 'refresh-to-delete' not in str(row)
        for row in listing
    )
    assert list_connections(other) == []

    assert delete_credential(user_id, 'qieman') is True
    assert delete_credential(user_id, 'qieman') is False
    assert load_credential(user_id, 'qieman') is None
    assert load_credential(user_id, 'tzzb') is not None


def test_pkce_challenge_is_s256():
    """PKCE verifier 不落库，challenge 必须是 S256（授权编排层复用）。"""
    import base64
    import hashlib

    verifier, challenge = pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    assert challenge == expected
    assert '=' not in challenge


def test_credential_write_commits_before_request_ends(keys, two_users, app):
    """请求内写凭据必须**当轮已提交**，不能挂在 teardown 事务上。

    2026-11-29 事故判据：修复前 ``_session_for_write`` 复用请求级共享会话，凭据
    ``flush`` 就占住 SQLite 写锁直到响应结束；同请求内另开连接（``tools_catalog``
    的目录落库）既读不到也写不进，只能等满 30s timeout 报 ``database is locked``。
    这里用「另一条连接是否立刻看得见」作判据——它同时覆盖「锁没被占」与「写入已可见」。
    """
    user_id, _ = two_users
    api_key = 'sk-' + 'reqscope' + '-token'

    with app.test_request_context('/api/mcp/connections/qieman/verify/'):
        save_static_token(user_id, 'qieman', api_key)
        # 独立连接 = 同请求内 sync_tools / 并发请求的视角
        with user_session_factory()() as probe:
            visible = (
                probe.query(UserMcpCredential.id)
                .filter(
                    UserMcpCredential.user_id == user_id,
                    UserMcpCredential.provider == 'qieman',
                )
                .count()
            )
        assert visible == 1


# ── 分域别名折叠（#1679）───────────────────────────────────────────────────
def test_wind_domain_alias_writes_to_the_wind_card(keys, two_users):
    """``wind_stock`` 的写入落 ``wind`` 那一行（用户只连一张卡）。"""
    from app.services.mcp.user_credentials import list_connections

    user_id, _ = two_users
    save_static_token(user_id, 'wind_stock', 'user-wind-token')

    providers = [row['provider'] for row in list_connections(user_id)]
    assert providers == ['wind'], '分域别名不该在连接列表里造出第二张卡'
    assert load_credential(user_id, 'wind_stock').token == 'user-wind-token', '读回来也认别名'
    assert load_credential(user_id, 'wind').token == 'user-wind-token'


def test_deleting_wind_card_clears_every_domain(keys, two_users):
    """断开万得一张卡 ⇒ 四个域一起失效（同一个凭据行）。"""
    from app.services.mcp.user_credentials import delete_credential

    user_id, _ = two_users
    save_static_token(user_id, 'wind', 'user-wind-token')

    assert delete_credential(user_id, 'wind_index') is True
    assert load_credential(user_id, 'wind') is None


# ── 刷新后重读可见性（2026-12-19 真机事故）────────────────────────────────
#
# 现象（用户实测日志）：且慢连接校验偶发「连接失败，请更换 Key」，**再点一次就好**。
# 日志里 ``POST /oauth/token`` 返回 200 后 43ms 即 400，其间没有任何上游 MCP 请求
# ⇒ 失败发生在本地凭据读取，不是上游拒绝。
#
# 根因：``user_token_with_refresh`` 在同一请求内先读旧凭据判过期（请求级共享 Session
# 把该行载入 identity map 并持有 WAL 读快照），随后 ``oauth.refresh`` 经**另一条连接**
# 写入新 token 并提交，再回来重读时复用的仍是那个 Session ⇒ 读到的还是过期行。
# 刷新明明成功，用户却被告知授权失效。修复是双向的：读路径用独立短会话
# （``_session_for_read``），且刷新直接返回新 token、不再重读。


def test_refresh_result_is_visible_in_same_request(keys, two_users, app, monkeypatch):
    """同一请求内：凭据过期 → 刷新成功 → 取到的必须是新 token。"""
    from app.services.mcp import oauth

    user_id, _ = two_users
    save_oauth_token(
        user_id,
        'qieman',
        access_token='stale-token',
        refresh_token='rt-1',
        expires_in=-60,
        token_endpoint='https://stargate-partner.yingmi.com/oauth/token',
    )

    def fake_refresh(provider, uid):
        save_oauth_token(
            uid,
            provider,
            access_token='fresh-token',
            refresh_token='rt-2',
            expires_in=3600,
            token_endpoint='https://stargate-partner.yingmi.com/oauth/token',
        )
        return 'fresh-token'

    monkeypatch.setattr(oauth, 'refresh', fake_refresh)

    with app.test_request_context('/api/mcp/connections/qieman/verify/'):
        assert resolve_token('qieman', DataScope.USER_PRIVATE, user_id=user_id) == 'fresh-token'


def test_credential_read_does_not_share_request_session(keys, two_users, app):
    """读凭据必须用独立会话：请求级会话里读到的旧快照不得影响刷新后的可见性。

    判据：在请求上下文里先读一次（把行载入共享会话），再经另一条连接改写，
    第二次读必须看到新值。
    """
    user_id, _ = two_users
    save_static_token(user_id, 'qieman', 'first-key')
    assert load_credential(user_id, 'qieman').token == 'first-key'

    with app.test_request_context('/api/mcp/connections/qieman/verify/'):
        # 请求内先读一次：若读路径复用请求级会话，这一读就把旧行钉在 identity map 上
        assert load_credential(user_id, 'qieman').token == 'first-key'
        save_static_token(user_id, 'qieman', 'second-key')
        assert load_credential(user_id, 'qieman').token == 'second-key'
