# -*- coding: utf-8 -*-
"""MCP 应用市场目录 API：只读、服务级、双认证声明可见。"""


def test_provider_catalog_api_returns_capabilities_and_actions(client):
    resp = client.get('/api/mcp/providers/')
    assert resp.status_code == 200

    payload = resp.get_json()
    assert payload['message'] == 'ok'
    providers = payload['data']
    assert [item['provider'] for item in providers] == ['tzzb', 'qieman', 'ttfund', 'wind']

    qieman = providers[1]
    assert qieman['auth_types'] == ['oauth2', 'static_token']
    assert any(group['group'] == '投顾组合' for group in qieman['capabilities'])
    assert all('sampled' in action for action in qieman['actions'])

    # 扫码登录型连接器随目录下发，前端据此渲染「扫码登录」入口与二维码
    ttfund = providers[2]
    assert ttfund['auth_types'] == ['cli_login']
    assert ttfund['supports_sync'] is True
    assert any(action['action_key'] == 'TRADE_QUERY' for action in ttfund['actions'])

    # 万得（#1679）：用户自带 Token，API Key 认证；上游没有浏览器 OAuth，不伪造授权入口
    wind = providers[3]
    assert wind['auth_types'] == ['static_token']
    assert wind['preferred_auth_type'] == 'static_token'
    assert any(action['tool_name'] == 'get_index_fundamentals' for action in wind['actions'])
