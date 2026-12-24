# -*- coding: utf-8 -*-
"""AI 模型设置端点与对话选档接线测试（不触网、不触真库）。"""

import pytest
from cryptography.fernet import Fernet

from app.core.exceptions import SBException
from app.services.ai_recognizer import guards as ai_guards
from app.services.ai_recognizer import llm_openrouter, llm_selection, llm_user_config


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv('LLM_CREDENTIAL_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv('LLM_CREDENTIAL_KEY_VERSION', raising=False)
    monkeypatch.setenv('OPENROUTER_API_KEY', 'or-test-key')
    monkeypatch.setenv('AGENT_FREE_DAILY_LIMIT', '5')
    monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    ai_guards._RATE_LIMIT_BUCKETS.clear()
    ai_guards._MELTDOWN_STATE.clear()
    monkeypatch.setattr(
        llm_user_config.socket,
        'getaddrinfo',
        lambda *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )
    monkeypatch.setattr(
        llm_openrouter,
        'free_models',
        lambda **k: {
            'models': [
                {
                    'id': 'vendor/free-a',
                    'name': 'Free A',
                    'provider': 'vendor',
                    'context_length': 8192,
                    'supports_response_format': True,
                },
            ],
            'updated_at': '2026-12-19T00:00:00Z',
            'stale': False,
            'available': True,
        },
    )


def _create_payload(name='My DS'):
    return {
        'name': name,
        'base_url': 'https://api.deepseek.com/v1',
        'model_id': 'deepseek-chat',
        'api_key': 'sk-user-secret-4321',
    }


def test_models_catalog_default(client):
    resp = client.get('/api/agent/models/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['selection']['kind'] == 'system'
    assert data['free']['available'] is True
    assert data['free']['models'][0]['id'] == 'vendor/free-a'
    assert data['custom'] == []
    assert data['free_quota']['quota'] == 5


def test_llm_config_crud_probe_test_and_selection(client, monkeypatch):
    resp = client.post('/api/agent/llm-configs/', json=_create_payload())
    assert resp.status_code == 200
    created = resp.get_json()['data']
    assert created['api_key_masked'] == '****4321'
    assert 'sk-user-secret-4321' not in resp.get_data(as_text=True)
    cid = created['id']

    listed = client.get('/api/agent/llm-configs/').get_json()['data']
    assert [c['id'] for c in listed] == [cid]
    assert listed[0]['api_key_masked'] == '********'

    updated = client.put(f'/api/agent/llm-configs/{cid}/', json={'name': 'Renamed', 'model_id': 'deepseek-reasoner'})
    assert updated.status_code == 200
    assert updated.get_json()['data']['name'] == 'Renamed'
    assert updated.get_json()['data']['model_id'] == 'deepseek-reasoner'

    # probe（用已保存配置的 Key）
    class _GetResp:
        status_code = 200

        def json(self):
            return {'data': [{'id': 'deepseek-reasoner'}, {'id': 'deepseek-chat'}]}

    monkeypatch.setattr(llm_user_config.requests, 'get', lambda *a, **k: _GetResp())
    probe = client.post('/api/agent/llm-configs/probe/', json={'config_id': cid})
    assert probe.status_code == 200
    assert probe.get_json()['data']['models'] == ['deepseek-chat', 'deepseek-reasoner']

    # test connection
    class _PostResp:
        status_code = 200

        def json(self):
            return {'choices': [{'message': {'content': 'OK'}}]}

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None, allow_redirects=True):
        captured.update({'url': url, 'headers': headers, 'json': json})
        return _PostResp()

    monkeypatch.setattr(llm_user_config.requests, 'post', fake_post)
    test_resp = client.post('/api/agent/llm-configs/test/', json={'config_id': cid})
    assert test_resp.status_code == 200
    assert test_resp.get_json()['data']['ok'] is True
    assert captured['url'] == 'https://api.deepseek.com/v1/chat/completions'
    assert captured['headers']['Authorization'] == 'Bearer sk-user-secret-4321'
    assert 'sk-user-secret-4321' not in test_resp.get_data(as_text=True)

    # selection
    sel = client.put('/api/agent/model-selection/', json={'kind': 'custom', 'config_id': cid})
    assert sel.status_code == 200
    assert sel.get_json()['data']['kind'] == 'custom'
    catalog = client.get('/api/agent/models/').get_json()['data']
    assert catalog['selection']['config_id'] == cid

    # delete config → catalog 容错报 stale selection，但不 500
    deleted = client.delete(f'/api/agent/llm-configs/{cid}/')
    assert deleted.status_code == 200
    catalog2 = client.get('/api/agent/models/').get_json()['data']
    assert catalog2['selection_error']
    assert catalog2['custom'] == []


def test_free_selection_skips_system_budget_and_binds_provider(client, monkeypatch):
    from app.domains.agent import views as agent_views

    resp = client.put('/api/agent/model-selection/', json={'kind': 'openrouter_free', 'model': 'vendor/free-a'})
    assert resp.status_code == 200

    seen = {}

    def fake_run_agent(**kwargs):
        provider = llm_selection.active_provider()
        seen['provider'] = provider.name
        seen['model'] = provider.model
        return {
            'type': 'result',
            'content': 'ok',
            'session_id': kwargs['session'].session_id,
            'data': {},
        }

    monkeypatch.setattr(agent_views, 'run_agent', fake_run_agent)

    def budget_boom():
        raise AssertionError('免费档不应检查全站 token 预算')

    monkeypatch.setattr(ai_guards, 'check_token_budget', budget_boom)
    chat = client.post('/api/agent/chat/', json={'message': '你好'})
    assert chat.status_code == 200
    assert chat.get_json()['data']['type'] == 'result'
    assert seen == {'provider': 'openrouter', 'model': 'vendor/free-a'}

    catalog = client.get('/api/agent/models/').get_json()['data']
    assert catalog['free_quota']['used'] == 1

    # 系统档仍检查全站预算 → 预算耗尽时 503
    client.put('/api/agent/model-selection/', json={'kind': 'system'})

    def budget_exhausted():
        raise SBException(code=503, message='预算用完', status_code=503)

    monkeypatch.setattr(ai_guards, 'check_token_budget', budget_exhausted)
    blocked = client.post('/api/agent/chat/', json={'message': '你好'})
    assert blocked.status_code == 503
    assert '预算' in blocked.get_json()['message']


def test_free_chat_refunds_quota_on_agent_error(client, monkeypatch):
    from app.domains.agent import views as agent_views

    assert (
        client.put(
            '/api/agent/model-selection/', json={'kind': 'openrouter_free', 'model': 'vendor/free-a'}
        ).status_code
        == 200
    )
    monkeypatch.setattr(
        agent_views,
        'run_agent',
        lambda **kwargs: {'type': 'error', 'content': '上游失败', 'session_id': kwargs['session'].session_id},
    )
    chat = client.post('/api/agent/chat/', json={'message': '你好'})
    assert chat.status_code == 200
    catalog = client.get('/api/agent/models/').get_json()['data']
    assert catalog['free_quota']['used'] == 0


def test_invalid_selection_rejected_and_not_persisted(client):
    bad = client.put('/api/agent/model-selection/', json={'kind': 'openrouter_free', 'model': 'missing/model'})
    assert bad.status_code == 400
    catalog = client.get('/api/agent/models/').get_json()['data']
    assert catalog['selection']['kind'] == 'system'


def test_free_stream_preflight_404_refunds_quota(client):
    """免费档流式请求在流开始前 404（会话不存在）：已消费的额度要退回且不泄漏。"""
    assert (
        client.put(
            '/api/agent/model-selection/', json={'kind': 'openrouter_free', 'model': 'vendor/free-a'}
        ).status_code
        == 200
    )
    resp = client.post('/api/agent/chat/stream/', json={'message': '你好', 'session_id': 'sess-missing'})
    assert resp.status_code == 404
    catalog = client.get('/api/agent/models/').get_json()['data']
    assert catalog['free_quota']['used'] == 0
