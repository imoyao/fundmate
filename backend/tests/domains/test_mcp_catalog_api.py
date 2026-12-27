# -*- coding: utf-8 -*-
"""MCP 应用市场目录 API：只读、服务级、双认证声明可见。"""


def test_provider_catalog_api_returns_capabilities_and_actions(client):
    resp = client.get('/api/mcp/providers/')
    assert resp.status_code == 200

    payload = resp.get_json()
    assert payload['message'] == 'ok'
    providers = payload['data']
    # 四家 ETF 数据连接卡（2026-12-18）与 IMA（#4139）追加在 wind 之后
    assert [item['provider'] for item in providers] == [
        'tzzb',
        'qieman',
        'ttfund',
        'wind',
        'htbr',
        'efund',
        'etfirst',
        'fsfund',
        'ima',
    ]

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

    # ETF 数据四家：与万得同为 static_token，走用户自己的 Key
    etf_cards = {item['provider']: item for item in providers[4:-1]}
    assert set(etf_cards) == {'htbr', 'efund', 'etfirst', 'fsfund'}
    for card in etf_cards.values():
        assert card['auth_types'] == ['static_token']
        assert card['preferred_auth_type'] == 'static_token'
        assert card['supports_sync'] is False
        assert {group['group'] for group in card['capabilities']} == {'ETF与指数数据'}

    # IMA（#4139）：接入既有连接页，static_token 单通道、无对账同步入口
    ima = providers[-1]
    assert ima['auth_types'] == ['static_token']
    assert ima['preferred_auth_type'] == 'static_token'
    assert ima['supports_sync'] is False
    assert '账号级' in ima['description']
