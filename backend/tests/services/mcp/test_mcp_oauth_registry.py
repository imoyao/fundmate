# -*- coding: utf-8 -*-
"""注册集合漂移自愈回归（2026-12-10 invalid_redirect_uri 通用解）。

红线：
- 注册集合与当前配置一致 ⇒ 重启复用，不打上游；
- 集合漂移 / 老行无集合 ⇒ 自动重新 DCR、集合同步落库、旧凭据标需重连；
- env 预置 client_id 仍优先，且不做本地注册改写。
"""

import pytest
from cryptography.fernet import Fernet

from app.core.db_factory import user_session_factory
from app.models.user_mcp_credential import UserMcpCredential
from app.services.mcp import oauth
from app.services.mcp.oauth_client_store import save_client_id
from app.services.mcp.oauth_registry import (
    STALE_ERROR_KIND,
    read_registration,
    save_registration,
)


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv('MCP_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('MCP_CREDENTIAL_KEY_VERSION', '1')
    monkeypatch.delenv('MCP_TZZB_CLIENT_ID', raising=False)
    monkeypatch.delenv('MCP_OAUTH_REDIRECT_URIS', raising=False)
    monkeypatch.setenv('MCP_OAUTH_REDIRECT_URI', 'http://127.0.0.1:5000/api/mcp/oauth/callback/')


def _seed_credential(provider='tzzb', user_id=99001):
    db = user_session_factory()()
    try:
        db.add(
            UserMcpCredential(
                user_id=user_id,
                provider=provider,
                auth_type='oauth2',
                cipher_text='test-only',
                status='active',
            )
        )
        db.commit()
    finally:
        db.close()


def _credential_state(provider='tzzb'):
    db = user_session_factory()()
    try:
        row = db.query(UserMcpCredential).filter(UserMcpCredential.provider == provider).first()
        return (row.status, row.last_error_kind) if row else None
    finally:
        db.close()


def test_stable_registration_reuses_client_id(keys, monkeypatch, db):
    config = oauth.provider_config('tzzb')
    save_registration('tzzb', 'stable-cid', config.redirect_uris())

    def exploding_post(url, data, as_json=False):
        raise AssertionError('集合一致时不应重新注册')

    monkeypatch.setattr(oauth, '_http_post', exploding_post)
    assert oauth.client_id_for(config) == 'stable-cid'


def test_drift_reregisters_and_marks_credentials_stale(keys, monkeypatch, db):
    """改配置后不再需要人工删库：自动换新 id + 集合同步 + 旧凭据需重连。"""
    config = oauth.provider_config('tzzb')
    save_registration('tzzb', 'old-cid', ('http://old-host/api/mcp/oauth/callback/',))
    _seed_credential()
    calls = []

    def fake_post(url, data, as_json=False):
        calls.append(data)
        return {'client_id': 'new-cid'}

    monkeypatch.setattr(oauth, '_http_post', fake_post)
    assert oauth.client_id_for(config) == 'new-cid'
    assert len(calls) == 1
    assert calls[0]['redirect_uris'] == list(config.redirect_uris())
    assert read_registration('tzzb') == ('new-cid', config.redirect_uris())
    assert _credential_state() == ('expired', STALE_ERROR_KIND)


def test_legacy_row_without_set_auto_heals(keys, monkeypatch, db):
    """存量行只有 client_id、没有集合 ⇒ 按未知集合重新注册。"""
    config = oauth.provider_config('tzzb')
    save_client_id('tzzb', 'legacy-cid')
    monkeypatch.setattr(oauth, '_http_post', lambda *a, **k: {'client_id': 'healed-cid'})

    assert oauth.client_id_for(config) == 'healed-cid'
    assert read_registration('tzzb') == ('healed-cid', config.redirect_uris())


def test_preset_client_id_skips_registry(keys, monkeypatch, db):
    monkeypatch.setenv('MCP_TZZB_CLIENT_ID', 'preset-cid')
    monkeypatch.setattr(oauth, '_http_post', lambda *a, **k: {'client_id': 'unused'})

    assert oauth.client_id_for(oauth.provider_config('tzzb')) == 'preset-cid'
    assert read_registration('tzzb') == (None, None)


def test_set_change_updates_callback_uris(keys, monkeypatch, db):
    """配置从旧单值改成多条候选：注册集合跟着变，而不是等人删库。"""
    config = oauth.provider_config('tzzb')
    save_registration('tzzb', 'old-cid', config.redirect_uris())
    monkeypatch.setenv(
        'MCP_OAUTH_REDIRECT_URIS',
        'http://localhost:8848/api/mcp/oauth/callback/,http://127.0.0.1:8000/api/mcp/oauth/callback/',
    )
    seen = []

    def fake_post(url, data, as_json=False):
        seen.append(data['redirect_uris'])
        return {'client_id': 're-registered'}

    monkeypatch.setattr(oauth, '_http_post', fake_post)
    assert oauth.client_id_for(config) == 're-registered'
    assert seen == [
        [
            'http://localhost:8848/api/mcp/oauth/callback/',
            'http://127.0.0.1:8000/api/mcp/oauth/callback/',
        ]
    ]
