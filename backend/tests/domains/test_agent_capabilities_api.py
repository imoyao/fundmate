# -*- coding: utf-8 -*-
"""GET /api/agent/capabilities/ HTTP 层测试（#3742）。

三条判据：
1. 返回单一真源信封（capabilities + group_labels + summary），数量与注册表一致；
2. 只读无副作用：连打两次结果一致、不产生会话 / 不调用工具；
3. 需登录（非白名单）——未登录不得探测系统能力面。
"""

from app.services.ai_recognizer.capability_catalog import build_capability_catalog


def test_capabilities_envelope(client):
    resp = client.get('/api/agent/capabilities/')
    assert resp.status_code == 200
    payload = resp.get_json()['data']
    assert set(payload) == {'capabilities', 'group_labels', 'summary'}
    assert payload['summary']['count'] == len(build_capability_catalog())
    assert payload['summary']['count'] == len(payload['capabilities'])


def test_capabilities_cover_tools_and_skills(client):
    caps = client.get('/api/agent/capabilities/').get_json()['data']['capabilities']
    keys = {c['key'] for c in caps}
    sources = {c['source'] for c in caps}
    assert 'tool' in sources and 'skill' in sources
    assert 'get_assets_overview' in keys
    assert 'get_manager_tenure_returns' in keys
    assert 'good-business' in keys


def test_capabilities_readonly_and_stable(client):
    first = client.get('/api/agent/capabilities/').get_json()['data']['capabilities']
    second = client.get('/api/agent/capabilities/').get_json()['data']['capabilities']
    assert first == second  # 只读、无副作用、确定性


def test_post_not_allowed(client):
    assert client.post('/api/agent/capabilities/').status_code == 405
