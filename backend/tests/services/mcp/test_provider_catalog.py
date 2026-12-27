# -*- coding: utf-8 -*-
"""MCP 服务 / 动作目录：seed 幂等、双认证解析、采样对齐。"""

from app.services.mcp.provider_catalog import (
    dump_auth_types,
    list_provider_catalog,
    parse_auth_types,
    seed_provider_catalog,
)
from app.services.mcp.tools_catalog import sync_tools


def test_auth_types_roundtrip_filters_unknown_values():
    assert parse_auth_types(dump_auth_types(['oauth2', 'static_token', 'cli_login'])) == [
        'oauth2',
        'static_token',
        'cli_login',
    ]
    # 非法 JSON / 非数组 / 未登记取值都按空处理，绝不把原始字符串上屏
    assert parse_auth_types('not json') == []
    assert parse_auth_types('{"oauth2": true}') == []
    assert parse_auth_types('["oauth2","evil.example.com"]') == ['oauth2']
    assert parse_auth_types(None) == []


def test_seed_is_idempotent_and_catalog_has_both_auth_types(app):
    first = seed_provider_catalog()
    second = seed_provider_catalog()
    assert first == second

    catalog = list_provider_catalog()
    # wind（#1679）：用户自带 Token 的服务卡，在连接器（ttfund）之后。
    # 四家 ETF 数据卡（2026-12-18）与 IMA（#4139）追加在末尾，各自用用户自己的凭据。
    assert [item['provider'] for item in catalog] == [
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
    tzzb, qieman, ttfund, wind = catalog[:4]
    etf_cards = {item['provider']: item for item in catalog[4:-1]}
    ima = catalog[-1]
    assert ima['auth_types'] == ['static_token']
    assert ima['preferred_auth_type'] == 'static_token'
    assert ima['supports_sync'] is False
    assert {group['group'] for group in ima['capabilities']} == {'研究资料'}

    assert tzzb['auth_types'] == ['oauth2']
    assert len(tzzb['actions']) == 15
    assert all(action['auth_types'] == ['oauth2'] for action in tzzb['actions'])
    assert {group['group'] for group in tzzb['capabilities']} == {
        '账户与持仓',
        '盈亏分析',
        '资金流水',
        '行情辅助',
    }

    # 且慢同时声明两种认证；能力分组来自动作定义表，不是 tools/list 采样
    assert qieman['auth_types'] == ['oauth2', 'static_token']
    assert qieman['preferred_auth_type'] == 'oauth2'
    assert {group['group'] for group in qieman['capabilities']} == {'行情辅助', '投顾组合'}

    # 连接器条目不手写：由适配器元数据 + 已启用只读能力派生（写操作与未启用 tier 不出现）
    assert ttfund['auth_types'] == ['cli_login']
    assert ttfund['preferred_auth_type'] == 'cli_login'
    assert ttfund['supports_sync'] is True
    assert [action['action_key'] for action in ttfund['actions']] == [
        'ACCOUNT_HOLDING',
        'TRADE_QUERY',
        'TTFUND_FAVOR_ZX',
    ]
    assert all(action['auth_types'] == ['cli_login'] for action in ttfund['actions'])
    assert {group['group'] for group in ttfund['capabilities']} == {
        '账户与持仓',
        '交易流水',
        '自选基金',
    }

    # 万得（#1679）：只支持粘贴 API Key（上游没有浏览器 OAuth 授权端点，不伪造）
    assert wind['auth_types'] == ['static_token']
    assert wind['preferred_auth_type'] == 'static_token'
    assert wind['supports_sync'] is False
    assert {group['group'] for group in wind['capabilities']} == {'指数数据', '基金数据', '股票数据'}

    # 四家 ETF 数据卡（2026-12-18）：全部 static_token，动作从 CAPABILITIES 派生。
    assert set(etf_cards) == {'htbr', 'efund', 'etfirst', 'fsfund'}
    # htbr 10 = 8 + manager_resolve / fund_resolve（2026-12-19 跨源 ID 映射）
    assert [len(etf_cards[p]['actions']) for p in ('htbr', 'efund', 'etfirst', 'fsfund')] == [10, 6, 4, 4]
    for card in etf_cards.values():
        assert card['auth_types'] == ['static_token']
        assert card['preferred_auth_type'] == 'static_token'
        assert card['supports_sync'] is False
        assert {group['group'] for group in card['capabilities']} == {'ETF与指数数据'}


def test_sampled_flag_comes_from_tools_catalog_not_action_definition(app):
    sync_tools('tzzb', [{'name': 'queryStockPosition', 'description': '上游原文'}])
    tzzb = next(item for item in list_provider_catalog() if item['provider'] == 'tzzb')
    by_key = {action['action_key']: action for action in tzzb['actions']}
    assert by_key['queryStockPosition']['sampled'] is True
    assert by_key['queryPnlSummary']['sampled'] is False
