# -*- coding: utf-8 -*-
"""OpenRouter 免费档 / 自定义 BYOK 配置 / 每轮选择解析的回归网。"""

import pytest
from cryptography.fernet import Fernet

from app.core.exceptions import SBException
from app.domains.agent.models import UserLlmConfig
from app.services.ai_recognizer import (
    llm_backup,
    llm_credentials,
    llm_free_quota,
    llm_openrouter,
    llm_providers,
    llm_retry,
    llm_selection,
    llm_user_config,
)


@pytest.fixture
def public_dns(monkeypatch):
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )


@pytest.fixture
def credential_key(monkeypatch):
    key = Fernet.generate_key().decode('ascii')
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', key)
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    return key


def _free_item(model_id='vendor/free-model', *, prompt='0', completion='0', context=8192, outputs=None):
    return {
        'id': model_id,
        'name': model_id,
        'pricing': {'prompt': prompt, 'completion': completion},
        'context_length': context,
        'architecture': {'output_modalities': outputs if outputs is not None else ['text']},
        'supported_parameters': ['response_format'],
    }


# ── OpenRouter 免费目录过滤 ──


def test_free_model_filter_rules(monkeypatch):
    monkeypatch.delenv('OPENROUTER_FREE_ALLOW', raising=False)
    monkeypatch.delenv('OPENROUTER_FREE_DENY', raising=False)
    assert llm_openrouter.is_free_model(_free_item())
    assert not llm_openrouter.is_free_model(_free_item(prompt='0.000001'))
    assert not llm_openrouter.is_free_model(_free_item(completion='0.1'))
    assert not llm_openrouter.is_free_model(_free_item(context=1024))
    assert not llm_openrouter.is_free_model(_free_item(outputs=['image']))
    assert llm_openrouter.is_free_model({**_free_item(), 'architecture': {}})


def test_free_model_env_allow_deny(monkeypatch):
    monkeypatch.setenv('OPENROUTER_FREE_DENY', 'vendor/bad-*')
    monkeypatch.setenv('OPENROUTER_FREE_ALLOW', 'vendor/*,other/*')
    assert not llm_openrouter.is_free_model(_free_item('vendor/bad-1'))
    assert llm_openrouter.is_free_model(_free_item('vendor/good-1'))
    assert not llm_openrouter.is_free_model(_free_item('unknown/good-1'))


def test_free_catalog_stale_cache_on_refresh_failure(monkeypatch):
    saved = dict(llm_openrouter._CACHE)
    try:
        llm_openrouter._CACHE.update(
            {'ts': 0.0, 'models': [{'id': 'vendor/free', 'name': 'Free'}], 'updated_at': '2026-01-01T00:00:00Z'}
        )

        def boom():
            raise RuntimeError('network down')

        monkeypatch.setattr(llm_openrouter, '_fetch_remote', boom)
        out = llm_openrouter.free_models()
        assert out['stale'] is True and out['available'] is True
        assert out['models'][0]['id'] == 'vendor/free'

        llm_openrouter._CACHE.update({'ts': 0.0, 'models': [], 'updated_at': None})
        out = llm_openrouter.free_models()
        assert out['available'] is False and out['models'] == []
    finally:
        llm_openrouter._CACHE.clear()
        llm_openrouter._CACHE.update(saved)


def test_free_catalog_filters_and_sorts(monkeypatch):
    saved = dict(llm_openrouter._CACHE)
    try:
        rows = [
            _free_item('zeta/free'),
            _free_item('alpha/free'),
            _free_item('paid/model', prompt='0.01'),
            'not-a-dict',
        ]
        monkeypatch.setattr(
            llm_openrouter,
            '_fetch_remote',
            lambda: sorted(
                [llm_openrouter._to_public(x) for x in rows if isinstance(x, dict) and llm_openrouter.is_free_model(x)],
                key=lambda m: m['id'],
            ),
        )
        llm_openrouter._CACHE.update({'ts': 0.0, 'models': [], 'updated_at': None})
        out = llm_openrouter.free_models(force=True)
        assert [m['id'] for m in out['models']] == ['alpha/free', 'zeta/free']
        assert out['models'][0]['supports_response_format'] is True
    finally:
        llm_openrouter._CACHE.clear()
        llm_openrouter._CACHE.update(saved)


# ── 凭据加密 ──


def test_credentials_encrypt_mask_and_missing_key(monkeypatch):
    key = Fernet.generate_key().decode('ascii')
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', key)
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    cipher = llm_credentials.encrypt_secret('sk-secret-1234', 1)
    assert 'sk-secret-1234' not in cipher
    assert llm_credentials.decrypt_secret(cipher, 1) == 'sk-secret-1234'
    assert llm_credentials.mask_key('sk-secret-1234') == '****1234'

    monkeypatch.delenv('LLM_CREDENTIAL_KEY', raising=False)
    with pytest.raises(llm_credentials.LLMCredentialKeyMissing):
        llm_credentials.encrypt_secret('sk-x', 1)


def test_credentials_corrupt_cipher(monkeypatch):
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    with pytest.raises(llm_credentials.LLMCredentialCorrupt):
        llm_credentials.decrypt_secret('not-a-token', 1)


# ── URL / 模型 ID 校验（SSRF 边界）──


def test_base_url_validation_rejects_unsafe_inputs(monkeypatch):
    monkeypatch.delenv('OPENROUTER_FREE_ALLOW', raising=False)
    for bad in [
        '',
        'http://api.example.com/v1',
        'https://user:pw@api.example.com/v1',
        'https://api.example.com/v1?x=1',
    ]:
        with pytest.raises(SBException):
            llm_user_config.validate_base_url(bad)
    with pytest.raises(SBException):
        llm_user_config.validate_base_url('https://localhost/v1')
    with pytest.raises(SBException):
        llm_user_config.validate_model_id('bad model id')


def test_base_url_validation_checks_dns_public(monkeypatch):
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('10.0.0.8', 0))],
    )
    with pytest.raises(SBException):
        llm_user_config.validate_base_url('https://api.example.com/v1/')
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )
    assert llm_user_config.validate_base_url('https://API.Example.com/v1/') == 'https://api.example.com/v1'


# ── CRUD + 选择解析 ──


def test_config_crud_and_selection_resolution(db, public_dns, credential_key, monkeypatch):
    data = {
        'name': 'My DeepSeek',
        'base_url': 'https://api.deepseek.com/v1/',
        'model_id': 'deepseek-chat',
        'api_key': 'sk-user-secret-9999',
        'supports_response_format': False,
    }
    row = llm_user_config.create_config(db, 1, data)
    db.commit()
    assert isinstance(row, UserLlmConfig)
    assert row.base_url == 'https://api.deepseek.com/v1'
    assert 'sk-user-secret-9999' not in row.api_key_cipher
    out = llm_user_config.list_configs(db, 1)[0]
    assert out['api_key_masked'] == '********'
    assert 'api_key' not in out

    selection = llm_user_config.save_selection(db, 1, {'kind': 'custom', 'config_id': row.id})
    db.commit()
    assert selection.kind == llm_selection.CUSTOM and selection.config_id == row.id
    spec = selection.spec
    assert spec.endpoint == 'https://api.deepseek.com/v1/chat/completions'
    assert spec.model == 'deepseek-chat'
    assert spec.api_key == 'sk-user-secret-9999'
    assert spec.is_agent is True and spec.strip_thinking is True
    assert spec.charge == 'user' and spec.supports_response_format is False

    resolved = llm_user_config.resolve_selection(db, 1)
    assert resolved.kind == llm_selection.CUSTOM and resolved.config_id == row.id

    llm_user_config.delete_config(db, 1, row.id)
    db.commit()
    with pytest.raises(SBException):
        llm_user_config.resolve_selection(db, 1)


def test_create_config_duplicate_and_max_limit(db, public_dns, credential_key, monkeypatch):
    monkeypatch.setenv('LLM_USER_CONFIG_MAX', '1')
    data = {'name': 'A', 'base_url': 'https://api.example.com', 'model_id': 'm', 'api_key': 'sk-1'}
    llm_user_config.create_config(db, 1, data)
    db.commit()
    with pytest.raises(SBException):
        llm_user_config.create_config(db, 1, data)
    with pytest.raises(SBException):
        llm_user_config.create_config(
            db, 1, {'name': 'B', 'base_url': 'https://api.example.com', 'model_id': 'm', 'api_key': 'sk-2'}
        )


def test_resolve_free_selection_and_fail_loud(db, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'or-key')
    monkeypatch.setattr(
        llm_openrouter,
        'free_models',
        lambda **k: {
            'models': [{'id': 'vendor/free', 'name': 'Free', 'supports_response_format': True}],
            'updated_at': None,
            'stale': False,
            'available': True,
        },
    )
    selection = llm_user_config.save_selection(db, 1, {'kind': 'openrouter_free', 'model': 'vendor/free'})
    db.commit()
    assert selection.kind == llm_selection.OPENROUTER_FREE
    assert selection.spec.model == 'vendor/free'
    assert selection.spec.charge == 'free' and selection.spec.is_agent is True
    assert selection.spec.supports_response_format is True
    assert selection.spec.extra_headers

    with pytest.raises(SBException):
        llm_user_config.resolve_selection_value(db, 1, {'kind': 'openrouter_free', 'model': 'not/in-catalog'})
    with pytest.raises(SBException):
        llm_user_config.resolve_selection_value(db, 1, {'kind': 'weird'})
    with pytest.raises(SBException):
        llm_user_config.resolve_selection_value(db, 1, {'kind': 'custom', 'config_id': 9999})


def test_corrupt_selection_preference_fails_loud(db):
    from app.domains.users.models import UserPreference

    db.add(UserPreference(user_id=1, key=llm_user_config.SELECTION_PREF_KEY, value='{bad json'))
    db.commit()
    with pytest.raises(SBException):
        llm_user_config.resolve_selection(db, 1)


def test_default_selection_uses_byok_without_explicit_preference(db, public_dns, credential_key):
    """无显式偏好时，新增 BYOK 配置即刻默认生效；删光后回落系统档。"""
    assert llm_user_config.resolve_selection(db, 1).kind == llm_selection.SYSTEM

    def _make_config(name):
        return llm_user_config.create_config(
            db,
            1,
            {'name': name, 'base_url': 'https://api.example.com/v1', 'model_id': 'm1', 'api_key': 'sk-user-1'},
        )

    first = _make_config('First')
    db.commit()
    sel = llm_user_config.resolve_selection(db, 1)
    assert sel.kind == llm_selection.CUSTOM and sel.config_id == first.id
    assert sel.spec.charge == 'user'

    second = _make_config('Second')
    db.commit()
    assert llm_user_config.resolve_selection(db, 1).config_id == second.id

    llm_user_config.delete_config(db, 1, second.id)
    llm_user_config.delete_config(db, 1, first.id)
    db.commit()
    assert llm_user_config.resolve_selection(db, 1).kind == llm_selection.SYSTEM


def test_explicit_preference_overrides_default_byok(db, public_dns, credential_key, monkeypatch):
    """显式选过 openrouter_free / system 后，新增 BYOK 配置不覆盖该偏好。"""
    monkeypatch.setenv('OPENROUTER_API_KEY', 'or-key')
    monkeypatch.setattr(
        llm_openrouter,
        'free_models',
        lambda **k: {
            'models': [{'id': 'vendor/free', 'name': 'Free', 'supports_response_format': True}],
            'updated_at': None,
            'stale': False,
            'available': True,
        },
    )
    llm_user_config.save_selection(db, 1, {'kind': 'openrouter_free', 'model': 'vendor/free'})
    db.commit()
    llm_user_config.create_config(
        db,
        1,
        {'name': 'Mine', 'base_url': 'https://api.example.com/v1', 'model_id': 'm1', 'api_key': 'sk-user-1'},
    )
    db.commit()
    assert llm_user_config.resolve_selection(db, 1).kind == llm_selection.OPENROUTER_FREE

    llm_user_config.save_selection(db, 1, {'kind': 'system'})
    db.commit()
    assert llm_user_config.resolve_selection(db, 1).kind == llm_selection.SYSTEM


# ── 路由覆盖 / 备用兜底 ──


def test_route_uses_active_selection_only_for_agent_tier(monkeypatch):
    monkeypatch.setenv('AGENT_LLM_PROVIDER', 'deepseek')
    monkeypatch.setenv('DEEPSEEK_CHAT_API_KEY', 'sk-ds')
    ark = llm_providers.ark_spec('https://ark.example/chat', 'ark-key', 'ark-model')
    custom = llm_providers.ProviderSpec(
        name='custom:1',
        endpoint='https://api.example.com/chat/completions',
        api_key='sk-user',
        model='my-model',
        strip_thinking=True,
        supports_image=False,
        is_agent=True,
        charge='user',
    )
    spec, used = llm_providers.route('ark-model', agent_default='ark-model', ark=ark)
    assert spec.name == 'deepseek'

    with llm_selection.use_provider(custom):
        spec, used = llm_providers.route('ark-model', agent_default='ark-model', ark=ark)
        assert spec.name == 'custom:1' and used == 'my-model'
        # OCR / 显式模型档不受用户选择影响
        spec_ocr, _ = llm_providers.route(None, agent_default='ark-model', ark=ark)
        assert spec_ocr.name == 'ark'


def test_backup_eligible_only_for_system_agent_tier(monkeypatch):
    monkeypatch.setenv('LLM_BACKUP_ENABLED', '1')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'or-key')
    monkeypatch.setenv('OPENROUTER_MODEL', 'vendor/free')
    ark = llm_providers.ProviderSpec(
        'ark',
        'https://ark.example/chat',
        'ark-key',
        'ark-model',
        strip_thinking=False,
        supports_image=True,
        is_agent=True,
    )
    custom = llm_providers.ProviderSpec(
        name='custom:1',
        endpoint='https://api.example.com/chat/completions',
        api_key='sk-user',
        model='my-model',
        strip_thinking=True,
        supports_image=False,
        is_agent=True,
        charge='user',
    )
    ocr = llm_providers.ark_spec('https://ark.example/chat', 'ark-key', 'ark-vision')
    assert llm_backup._eligible(ark) is True
    assert llm_backup._eligible(ocr) is False
    assert llm_backup._eligible(custom) is False
    with llm_selection.use_provider(custom):
        assert llm_backup._eligible(ark) is False


def test_non_stream_failure_falls_back_or_raises(monkeypatch):
    monkeypatch.setenv('LLM_BACKUP_ENABLED', '1')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'or-key')
    monkeypatch.setenv('OPENROUTER_MODEL', 'vendor/free')
    ark = llm_providers.ProviderSpec(
        'ark',
        'https://ark.example/chat',
        'ark-key',
        'ark-model',
        strip_thinking=False,
        supports_image=True,
        is_agent=True,
    )
    err = llm_retry.RetryExhausted('server', RuntimeError('boom'))
    captured = {}
    monkeypatch.setattr(llm_backup, 'call_openrouter', lambda payload, **kw: captured.update(kw) or 'ok')

    out = llm_backup.handle_non_stream_failure(
        {'model': 'ark-model', 'thinking': {'type': 'enabled'}, 'response_format': {'type': 'json'}},
        spec=ark,
        err=err,
        timeout=10,
        usage_sink={},
        should_abort=None,
    )
    assert out == 'ok'
    assert captured['spec'].name == 'openrouter' and captured['spec'].charge == 'free'

    custom = llm_providers.ProviderSpec(
        name='custom:1',
        endpoint='https://api.example.com/chat/completions',
        api_key='sk-user',
        model='my-model',
        strip_thinking=True,
        supports_image=False,
        is_agent=True,
        charge='user',
    )
    with pytest.raises(SBException):
        llm_backup.handle_non_stream_failure(
            {'model': 'my-model'}, spec=custom, err=err, timeout=10, usage_sink={}, should_abort=None
        )


# ── 免费配额 ──


def test_free_quota_consume_refund_and_limit(db, monkeypatch):
    monkeypatch.setenv('AGENT_FREE_DAILY_LIMIT', '2')
    assert llm_free_quota.consume_free_quota(1)['used'] == 1
    assert llm_free_quota.consume_free_quota(1)['used'] == 2
    with pytest.raises(SBException) as e:
        llm_free_quota.consume_free_quota(1)
    assert e.value.code == 3004
    llm_free_quota.refund_free_quota(1)
    assert llm_free_quota.free_quota_status(1)['remaining'] == 1
