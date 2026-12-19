# -*- coding: utf-8 -*-
"""凭据归属策略（#1679）：**用户能自己连的服务，一律用用户自己的 Token**。

红线三条（每条都是「错了没有红灯」的形态）：
1. 有用户身份 + 用户可连接的服务 ⇒ 即便平台 Token 配好了、能力是「公开市场」那一档，
   也**只**能用用户的 Token；用户没连就抛 ``McpUserTokenMissing``，绝不借平台额度；
2. 无用户身份（后台 job / 采样 / 探针）⇒ 平台 Token，行为与改动前逐字一致；
3. 万得的分域别名（``wind_stock`` / ``wind_fund`` / ``wind_index``）折叠到 ``wind``
   那一行凭据上 —— 用户连的是 ``wind`` 一张卡，别处查必须查得到。
"""

import pytest
from cryptography.fernet import Fernet

from app.services.mcp import user_credentials as uc
from app.services.mcp.credentials import DataScope, resolve_token
from app.services.mcp.errors import McpUserTokenMissing
from app.services.mcp.token_policy import (
    CREDENTIAL_ALIAS,
    USER_CONNECTABLE,
    card_name,
    connect_card,
    credential_domains,
    credential_key,
    is_user_connectable,
    uses_user_token,
)


@pytest.fixture()
def keys(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')


def test_user_connectable_is_the_three_cards_plus_wind_domains():
    # 2026-12-18 ETF 数据连接器接入：新增四家用户自带 Key 的服务。
    assert USER_CONNECTABLE == {
        'tzzb',
        'qieman',
        'wind',
        'htbr',
        'efund',
        'etfirst',
        'fsfund',
    }
    # 平台自带 Token 的服务不在列：用户连不了，也不该给「去连接」入口
    for provider in ('jnami', 'seefundgo'):
        assert not is_user_connectable(provider)


def test_wind_domains_fold_into_the_single_wind_card():
    for domain in ('wind_stock', 'wind_fund', 'wind_index'):
        assert credential_key(domain) == 'wind'
        assert is_user_connectable(domain), '分域别名也是用户可连接的（同一张 Token）'
        assert connect_card(domain) == 'wind'
    assert credential_domains('wind') == tuple(CREDENTIAL_ALIAS)
    assert credential_domains('qieman') == (), '没有分域的卡不能凭空造出分域'
    assert credential_key('qieman') == 'qieman'


def test_platform_only_provider_has_no_connect_entry():
    """``connect_card`` 是「去连接」的目标；平台自带 Token 的服务必须是 ``None``。"""
    assert connect_card('seefundgo') is None
    assert card_name('wind_stock') == '万得'


def test_uses_user_token_requires_a_user_identity():
    assert uses_user_token('qieman', 1) is True
    assert uses_user_token('qieman', None) is False, '后台 job 没有用户身份 ⇒ 平台 Token'
    assert uses_user_token('seefundgo', 1) is False, '用户连不了的服务 ⇒ 平台 Token'


def test_user_context_uses_user_token_even_for_public_scope(keys, db, monkeypatch):
    """**核心判据**：平台 Token 已配、能力是 PUBLIC_MARKET，有用户身份仍走用户的 Token。"""
    monkeypatch.setenv('WIND_MCP_TOKEN', 'platform-token-must-not-be-used')
    uc.save_static_token(7, 'wind', 'user-wind-token')

    assert resolve_token('wind', DataScope.PUBLIC_MARKET, user_id=7) == 'user-wind-token'


def test_user_context_without_connection_never_borrows_platform_token(keys, db, monkeypatch):
    """用户没连 ⇒ 抛专属错误（不回退平台 Token）——公开能力那一档同样如此。"""
    monkeypatch.setenv('WIND_MCP_TOKEN', 'platform-token-must-not-be-used')

    with pytest.raises(McpUserTokenMissing) as excinfo:
        resolve_token('wind', DataScope.PUBLIC_MARKET, user_id=7)

    assert 'platform-token-must-not-be-used' not in str(excinfo.value)
    assert 'platform-token-must-not-be-used' not in excinfo.value.user_message


def test_background_call_without_user_still_uses_platform_token(keys, monkeypatch):
    """无用户身份（job / 采样 / 探针）：平台 Token，行为与改动前逐字一致。"""
    monkeypatch.setenv('WIND_MCP_TOKEN', 'platform-token')

    assert resolve_token('wind', DataScope.PUBLIC_MARKET) == 'platform-token'
    assert resolve_token('wind_stock', DataScope.PUBLIC_MARKET) == 'platform-token'


def test_wind_domains_resolve_to_the_wind_card_credential(keys, db, monkeypatch):
    """用户连了 ``wind`` 一张卡 ⇒ 四个域都能取到同一张用户 Token（别名折叠）。"""
    monkeypatch.setenv('WIND_MCP_TOKEN', 'platform-token-must-not-be-used')
    uc.save_static_token(7, 'wind', 'user-wind-token')

    for provider in ('wind', 'wind_stock', 'wind_fund', 'wind_index'):
        assert resolve_token(provider, DataScope.PUBLIC_MARKET, user_id=7) == 'user-wind-token'


def test_user_connection_card_is_visible_in_connected_providers(keys, db):
    """``connected_providers`` 是能力目录 ``connected`` 字段的读者：别名也要折叠。"""
    uc.save_static_token(7, 'wind_stock', 'user-wind-token')
    assert 'wind' in uc.connected_providers(7)
    assert 'wind' not in uc.connected_providers(8), '按 user_id 隔离，不串号'
    assert uc.connected_providers(None) == frozenset(), '没有用户身份 ⇒ 不猜已连'
