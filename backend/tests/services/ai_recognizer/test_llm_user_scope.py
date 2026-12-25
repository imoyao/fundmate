# -*- coding: utf-8 -*-
"""用户级 LLM 选择作用域测试（#4079）：全站统一 resolve_selection + 预算分流 + fail-loud。"""

import pytest
from cryptography.fernet import Fernet

from app.core.exceptions import SBException
from app.services.ai_recognizer import (
    guards,
    llm_backup,
    llm_providers,
    llm_retry,
    llm_selection,
    llm_user_config,
    llm_user_scope,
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
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)


@pytest.fixture
def budget_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(guards, 'check_token_budget', lambda: calls.append(1))
    monkeypatch.setattr(guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    guards._RATE_LIMIT_BUCKETS.clear()
    guards._MELTDOWN_STATE.clear()
    yield calls
    guards._RATE_LIMIT_BUCKETS.clear()
    guards._MELTDOWN_STATE.clear()


def _byok_user(db, public_dns, credential_key):
    row = llm_user_config.create_config(
        db,
        1,
        {'name': 'Mine', 'base_url': 'https://api.example.com/v1', 'model_id': 'my-model', 'api_key': 'sk-user-1'},
    )
    db.commit()
    llm_user_config.save_selection(db, 1, {'kind': 'custom', 'config_id': row.id})
    db.commit()
    return row


def _ark():
    return llm_providers.ark_spec('https://ark.example/chat', 'ark-key', 'ark-agent')


def test_text_scope_routes_byok_without_system_budget(db, budget_calls, public_dns, credential_key):
    """纯文本场景（OCR 文本识别 / AI 摘要）：BYOK 生效且不触发系统 token 预算。"""
    _byok_user(db, public_dns, credential_key)
    with llm_user_scope.user_llm_scope(1, db=db, allow_text=True) as selection:
        assert selection.kind == llm_selection.CUSTOM
        assert llm_selection.allow_text_scope() is True
        spec, used = llm_providers.route(None, agent_default='ark-agent', ark=_ark())
        assert spec.charge == 'user' and spec.name.startswith('custom:')
        assert used == 'my-model'
        assert spec.supports_image is False
    assert budget_calls == []
    assert llm_selection.allow_text_scope() is False


def test_image_scope_rejects_text_byok_without_system_fallback(db, budget_calls, public_dns, credential_key):
    """图片场景遇纯文本 BYOK 直接显性报错，绝不静默回落系统视觉档。"""
    _byok_user(db, public_dns, credential_key)
    with pytest.raises(SBException) as exc:
        with llm_user_scope.user_llm_scope(1, db=db, require_image=True):
            pytest.fail('纯文本 BYOK 不应通过图片能力校验')
    assert '不支持图片识别' in exc.value.message
    assert budget_calls == []


def test_image_route_never_reads_user_override(db, budget_calls, public_dns, credential_key):
    """图片档在作用域内也不读用户覆盖（即使 allow_text=False）。"""
    _byok_user(db, public_dns, credential_key)
    with llm_user_scope.user_llm_scope(1, db=db) as selection:
        assert selection.kind == llm_selection.CUSTOM
        assert llm_selection.allow_text_scope() is False
        spec, used = llm_providers.route(None, agent_default='ark-agent', ark=_ark())
        assert spec.name == 'ark' and used == 'ark-agent'


def test_system_scope_checks_budget(db, budget_calls):
    """系统档保留 token 预算检查。"""
    with llm_user_scope.user_llm_scope(1, db=db, allow_text=True) as selection:
        assert selection.is_system is True
        spec, _ = llm_providers.route(None, agent_default='ark-agent', ark=_ark())
        assert spec.charge == 'system'
    assert len(budget_calls) == 1


def test_byok_failure_never_falls_back_to_system(db, budget_calls, public_dns, credential_key, monkeypatch):
    """BYO 上游失败时备用兜底不可用，且不发起系统模型调用。"""
    _byok_user(db, public_dns, credential_key)
    backup_calls = []
    monkeypatch.setenv('LLM_BACKUP_ENABLED', '1')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'or-key')
    monkeypatch.setenv('OPENROUTER_MODEL', 'vendor/free')
    monkeypatch.setattr(llm_backup, 'call_openrouter', lambda *a, **kw: backup_calls.append(1) or 'ok')

    with llm_user_scope.user_llm_scope(1, db=db, allow_text=True):
        spec, _ = llm_providers.route(None, agent_default='ark-agent', ark=_ark())
        assert spec.charge == 'user'
        assert llm_backup._eligible(spec) is False
        err = llm_retry.RetryExhausted('server', RuntimeError('boom'))
        with pytest.raises(SBException):
            llm_backup.handle_non_stream_failure(
                {'model': 'my-model'}, spec=spec, err=err, timeout=10, usage_sink={}, should_abort=None
            )
    assert backup_calls == []
    assert budget_calls == []
