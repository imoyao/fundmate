# -*- coding: utf-8 -*-
"""MCP 应用市场目录 API：只读、服务级、双认证声明可见。"""


def test_provider_catalog_api_returns_capabilities_and_actions(client):
    resp = client.get('/api/mcp/providers/')
    assert resp.status_code == 200

    payload = resp.get_json()
    assert payload['message'] == 'ok'
    providers = payload['data']
    assert [item['provider'] for item in providers] == ['tzzb', 'qieman']

    qieman = providers[1]
    assert qieman['auth_types'] == ['oauth2', 'static_token']
    assert any(group['group'] == '投顾组合' for group in qieman['capabilities'])
    assert all('sampled' in action for action in qieman['actions'])
