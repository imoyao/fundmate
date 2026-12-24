# -*- coding: utf-8 -*-
"""MCP 凭据路由单测（S2，#2490）。

这个文件的核心是一条**红线**：用户私有能力在用户没配 Token 时，**绝不回退系统 Token**。
它被写成 ``McpUserTokenMissing`` 而不是注释，因为回退是这条红线唯一真正的失效方式 ——
一旦发生，系统额度被用户私有请求消耗、数据归属错乱（别人的账户数据算到系统头上），
而且**没有任何红灯**。所以这里用类型断言把它钉死。

副线是「不猜」：未登记的 provider 抛错，而不是按 ``{NAME}_MCP_TOKEN`` 去猜变量名 ——
猜会让「没配」与「配错变量名」在故障现场无法区分。
"""

import pytest

from app.services.mcp.credentials import (
    DataScope,
    is_configured,
    resolve_token,
    system_token,
    token_env_name,
)
from app.services.mcp.errors import McpAuthError, McpTokenMissing, McpUserTokenMissing

_SYSTEM_TOKEN = 'sys-token-xyz'


@pytest.fixture
def qieman_token(monkeypatch):
    """配置好系统 Token（且慢真实环境里就是这么用的）。"""
    monkeypatch.setenv('QIEMAN_API_KEY', _SYSTEM_TOKEN)
    return _SYSTEM_TOKEN


def test_data_scope_values_are_stable_strings():
    """scope 会落 ``mcp_call_logs.scope``，值即契约。"""
    assert {s.value for s in DataScope} == {'public_market', 'platform_public', 'user_private'}


def test_user_private_never_falls_back_to_system_token(qieman_token):
    """**红线**：即便系统 Token 已配好，用户私有能力也必须抛错，不得代取。"""
    with pytest.raises(McpUserTokenMissing) as excinfo:
        resolve_token('qieman', DataScope.USER_PRIVATE, user_id='u-1')

    err = excinfo.value
    assert err.kind == 'user_token_missing'
    assert err.action == 'configure_token'
    # 凭据不得出现在任何可落日志的字段里
    assert _SYSTEM_TOKEN not in str(err)
    assert _SYSTEM_TOKEN not in err.user_message
    assert _SYSTEM_TOKEN not in err.detail


def test_user_private_without_system_token_also_raises_user_token_missing(monkeypatch):
    """未配系统 Token 时也不能退化成 ``McpTokenMissing``：缺的是**用户**凭据，提示语不同。"""
    monkeypatch.delenv('QIEMAN_API_KEY', raising=False)

    with pytest.raises(McpUserTokenMissing):
        resolve_token('qieman', DataScope.USER_PRIVATE)


@pytest.mark.parametrize('scope', [DataScope.PLATFORM_PUBLIC, DataScope.PUBLIC_MARKET, 'platform_public'])
def test_public_scopes_use_system_token(qieman_token, scope):
    """平台公开 / 公开市场能力走系统 Token；scope 传字符串同样成立（StrEnum 的调用方友好性）。"""
    assert resolve_token('qieman', scope) == _SYSTEM_TOKEN


def test_missing_or_blank_system_token_raises_token_missing(monkeypatch):
    """未配置 / 纯空白都算「没配」，且 ``action`` 指向"去配 Token"（而不是"等"或"报告"）。"""
    monkeypatch.delenv('QIEMAN_API_KEY', raising=False)
    with pytest.raises(McpTokenMissing) as excinfo:
        system_token('qieman')
    assert excinfo.value.action == 'configure_token'

    monkeypatch.setenv('QIEMAN_API_KEY', '   ')
    assert is_configured('qieman') is False
    with pytest.raises(McpTokenMissing):
        system_token('qieman')


def test_configured_token_is_stripped(monkeypatch):
    """真实 .env 里常带尾随空格：返回前统一 strip，否则空白会被拼进鉴权头而 401。"""
    monkeypatch.setenv('QIEMAN_API_KEY', '  tok-with-space  ')

    assert system_token('qieman') == 'tok-with-space'


def test_token_env_name_is_registry_not_guess():
    """新接一家服务必须显式登记变量名；未登记抛错，不按命名约定猜。"""
    assert token_env_name('qieman') == 'QIEMAN_API_KEY'
    assert token_env_name('wind') == 'WIND_MCP_TOKEN'

    with pytest.raises(ValueError):
        token_env_name('newco')


def test_is_configured_answers_boolean_without_raising_for_unknown_provider(monkeypatch):
    """health 免登录端点会遍历它，故未登记 provider 只能返回 False，不能抛。"""
    monkeypatch.delenv('QIEMAN_API_KEY', raising=False)

    assert is_configured('qieman') is False
    assert is_configured('newco') is False

    monkeypatch.setenv('QIEMAN_API_KEY', _SYSTEM_TOKEN)
    assert is_configured('qieman') is True


def test_unknown_scope_raises_value_error(qieman_token):
    """scope 写错必须当场炸，不能默认成公开能力（那会把私有请求送进系统额度）。"""
    with pytest.raises(ValueError):
        resolve_token('qieman', 'user-private-typo')


def test_is_configured_never_returns_the_value(monkeypatch):
    """只回答有没有，不返回值 —— 它是免登录端点的数据来源，返回值等于把凭据暴露出去。"""
    monkeypatch.setenv('QIEMAN_API_KEY', _SYSTEM_TOKEN)

    result = is_configured('qieman')

    assert result is True
    assert _SYSTEM_TOKEN not in repr(result)


# ── 过期自动刷新（#3323 真机暴露：oauth.refresh 零调用点）──────────────────
#
# 现象：tzzb 的 access_token 只活约 5 分钟（实测 15:08:58 签发 / 15:13:57 到期），
# 过期后账户列表与对账一律回「授权已失效，请重新连接」，而 refresh_token 还有效。
# 根因不是刷新写错，是 `oauth.refresh()` 从来没有调用点——`load_credential` 的注释
# 说「交给上层决定」，那个上层一直没写。
#
# 判据是三条行为，不是「能刷新」：①过期时恰好刷新一次再取；②没有 refresh_token
# 时不许乱刷（原样抛，前端要据此翻「重新授权」）；③刷新本身失败要抛出去，
# 不能吞成空 token（那会变成看不懂原因的 401）。


def _cred(token='stale', refresh_token='rt-1'):
    from app.services.mcp.user_credentials import UserCredential

    return UserCredential(
        provider='tzzb',
        auth_type='oauth2',
        token=token,
        refresh_token=refresh_token,
        expires_at=None,
        token_endpoint='https://example.invalid/token',
        key_version=1,
    )


@pytest.fixture
def expired_then_fresh(monkeypatch):
    """凭据先过期、刷新后变新鲜；返回调用计数与状态。"""
    from app.services.mcp import user_credentials as uc

    state = {'expired': True, 'refresh_calls': 0}

    def fake_load(user_id, provider, allow_expired=False):
        if state['expired'] and not allow_expired:
            raise McpAuthError('授权已过期，请重新连接', provider=provider)
        return _cred(token='stale' if state['expired'] else 'fresh-token')

    def fake_refresh(provider, user_id):
        state['refresh_calls'] += 1
        state['expired'] = False
        return 'fresh-token'  # 刷新直接交出新 token（2026-12-19 契约）

    monkeypatch.setattr(uc, 'load_credential', fake_load)
    monkeypatch.setattr(uc, '_refresh_credential', fake_refresh)
    return state


def test_expired_user_token_is_refreshed_once_then_reread(expired_then_fresh):
    """刷新一次即返回新 token：不再重读库（重读曾是「刷新成功却报失效」的现场）。"""
    assert resolve_token('tzzb', DataScope.USER_PRIVATE, user_id=4) == 'fresh-token'
    assert expired_then_fresh['refresh_calls'] == 1  # 只刷一次，不递归


def test_refreshed_token_is_used_without_rereading_storage(expired_then_fresh, monkeypatch):
    """刷新后的 token 必须直接来自刷新返回值，**不允许**再读一次库。

    判据是行为而非实现：刷新已成功，即便此刻读库仍返回过期凭据（旧快照 / identity
    map 的真实形态），结果也必须是新 token —— 否则用户会看到「刚刷新成功，
    验证却说授权失效，再点一次又好了」。
    """
    from app.services.mcp import user_credentials as uc

    real_load = uc.load_credential

    def stale_load(user_id, provider, allow_expired=False):
        # 模拟「写已提交，但本请求的读路径仍看到旧行」：首次判断过期，之后永远旧值
        if allow_expired:
            return real_load(user_id, provider, allow_expired=True)
        raise McpAuthError('授权已过期，请重新连接', provider=provider)

    monkeypatch.setattr(uc, 'load_credential', stale_load)

    assert resolve_token('tzzb', DataScope.USER_PRIVATE, user_id=4) == 'fresh-token'


def test_expired_without_refresh_token_does_not_try_refresh(monkeypatch):
    from app.services.mcp import user_credentials as uc

    refreshed = []
    monkeypatch.setattr(uc, '_refresh_credential', lambda *a: refreshed.append(1))
    # 没有 refresh_token ⇒ load_credential 按默认口径判过期并抛错
    monkeypatch.setattr(
        uc,
        'load_credential',
        lambda u, p, allow_expired=False: (
            _cred(refresh_token=None)
            if allow_expired
            else (_ for _ in ()).throw(McpAuthError('授权已过期', provider=p))
        ),
    )

    with pytest.raises(McpAuthError):
        resolve_token('tzzb', DataScope.USER_PRIVATE, user_id=4)

    assert refreshed == []


def test_refresh_failure_propagates_instead_of_returning_empty_token(monkeypatch):
    from app.services.mcp import user_credentials as uc

    monkeypatch.setattr(
        uc,
        'load_credential',
        lambda u, p, allow_expired=False: (
            _cred() if allow_expired else (_ for _ in ()).throw(McpAuthError('授权已过期', provider=p))
        ),
    )

    def boom(provider, user_id):
        raise McpAuthError('授权已失效，请重新连接', provider=provider)

    monkeypatch.setattr(uc, '_refresh_credential', boom)

    with pytest.raises(McpAuthError):
        resolve_token('tzzb', DataScope.USER_PRIVATE, user_id=4)
