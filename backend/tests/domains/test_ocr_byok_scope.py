# -*- coding: utf-8 -*-
"""OCR 入口模型选择统一接线测试（#4079）：文本走 BYOK、图片能力不匹配显性失败。"""

import base64

import pytest
from cryptography.fernet import Fernet

from app.services.ai_recognizer import guards, llm, llm_providers, llm_user_config


@pytest.fixture
def _byok_env(monkeypatch):
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )
    monkeypatch.setattr(guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    guards._RATE_LIMIT_BUCKETS.clear()
    guards._MELTDOWN_STATE.clear()
    yield
    guards._RATE_LIMIT_BUCKETS.clear()
    guards._MELTDOWN_STATE.clear()


def _setup_byok(client):
    resp = client.post(
        '/api/agent/llm-configs/',
        json={
            'name': 'My BYOK',
            'base_url': 'https://api.example.com/v1',
            'model_id': 'my-model',
            'api_key': 'sk-user-4321',
        },
    )
    assert resp.status_code == 200
    config_id = resp.get_json()['data']['id']
    resp = client.put('/api/agent/model-selection/', json={'kind': 'custom', 'config_id': config_id})
    assert resp.status_code == 200


def test_ocr_text_uses_byok_without_system_budget(client, _byok_env, monkeypatch):
    """OCR 文本识别通过统一作用域走 BYOK，不触发系统 token 预算。"""
    _setup_byok(client)
    budget_calls = []
    captured = []
    monkeypatch.setattr(guards, 'check_token_budget', lambda: budget_calls.append(1))

    def fake_call_llm(content, system_prompt, **kw):
        # 消费调用点真实路由决策，而不是只看 contextvar（否则 route 回落系统档时假绿）
        spec, used = llm_providers.route(
            None,
            agent_default='ark-agent',
            ark=llm_providers.ark_spec('https://ark.example/chat', 'ark-key', 'ark-agent'),
        )
        captured.append(spec)
        assert spec.charge == 'user' and used == 'my-model'
        return '[]'

    monkeypatch.setattr(llm, 'call_llm', fake_call_llm)
    resp = client.post('/api/ocr/parse/', json={'text': '请从这段复杂文本中提取基金信息'})
    assert resp.status_code == 200
    assert len(captured) == 1
    assert budget_calls == []


def test_ocr_image_rejects_text_byok_without_system_call(client, _byok_env, monkeypatch):
    """OCR 图片识别在纯文本 BYOK 下显性报错，不调用系统模型、不烧系统预算。"""
    _setup_byok(client)
    budget_calls = []
    llm_calls = []
    monkeypatch.setattr(guards, 'check_token_budget', lambda: budget_calls.append(1))
    monkeypatch.setattr(llm, 'call_llm', lambda *a, **kw: llm_calls.append(1) or '[]')

    resp = client.post('/api/ocr/recognize/', json={'image_base64': base64.b64encode(b'fake-image').decode('ascii')})
    assert resp.status_code == 400
    assert '不支持图片识别' in resp.get_json()['message']
    assert llm_calls == []
    assert budget_calls == []
