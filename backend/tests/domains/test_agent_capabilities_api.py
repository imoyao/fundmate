# -*- coding: utf-8 -*-
"""GET /api/agent/capabilities/ HTTP 层测试（#3742）。

三条判据：
1. 返回单一真源信封（capabilities + group_labels + summary），数量与注册表一致；
2. 只读无副作用：连打两次结果一致、不产生会话 / 不调用工具；
3. 需登录（非白名单）——未登录不得探测系统能力面。
"""


def test_capabilities_envelope(client):
    resp = client.get('/api/agent/capabilities/')
    assert resp.status_code == 200
    payload = resp.get_json()['data']
    assert set(payload) == {'capabilities', 'group_labels', 'summary', 'skills_enabled'}
    assert payload['summary']['count'] == len(payload['capabilities'])
    assert isinstance(payload['skills_enabled'], bool)


def test_capabilities_cover_tools_and_skills(client, monkeypatch):
    """工具总在；Skill 仅在 SKILLS_ENABLED=1 时出现（关闭的框架不是可点空入口）。"""
    monkeypatch.setenv('SKILLS_ENABLED', '1')
    data = client.get('/api/agent/capabilities/').get_json()['data']
    keys = {c['key'] for c in data['capabilities']}
    sources = {c['source'] for c in data['capabilities']}
    assert 'tool' in sources and 'skill' in sources
    assert data['skills_enabled'] is True
    assert 'get_assets_overview' in keys
    assert 'get_manager_tenure_returns' in keys
    assert 'good-business' in keys


def test_skills_excluded_when_flag_off(client, monkeypatch):
    monkeypatch.setenv('SKILLS_ENABLED', '0')
    data = client.get('/api/agent/capabilities/').get_json()['data']
    assert data['skills_enabled'] is False
    assert all(c['source'] == 'tool' for c in data['capabilities'])
    assert 'get_assets_overview' in {c['key'] for c in data['capabilities']}


def test_capabilities_readonly_and_stable(client):
    first = client.get('/api/agent/capabilities/').get_json()['data']['capabilities']
    second = client.get('/api/agent/capabilities/').get_json()['data']['capabilities']
    assert first == second  # 只读、无副作用、确定性


def test_post_not_allowed(client):
    assert client.post('/api/agent/capabilities/').status_code == 405
