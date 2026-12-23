# -*- coding: utf-8 -*-
"""#1943 portfolios.risk_profile：建/改组合带风险偏好，显式 null 能清空。"""

from __future__ import annotations


def _create(client, **extra):
    body = {'name': '风险偏好测试组合', **extra}
    return client.post('/api/portfolios/', json=body)


def test_create_portfolio_with_risk_profile(client):
    resp = _create(client, risk_profile='aggressive')
    assert resp.status_code == 200, resp.get_json()
    data = resp.get_json()['data']
    assert data['risk_profile'] == 'aggressive'
    pid = data['id']

    detail = client.get(f'/api/portfolios/{pid}/').get_json()['data']
    assert detail['risk_profile'] == 'aggressive'


def test_create_portfolio_without_risk_profile_is_null(client):
    resp = _create(client)
    assert resp.status_code == 200
    assert resp.get_json()['data']['risk_profile'] is None


def test_create_rejects_unknown_risk_profile(client):
    """非法枚举值 → 400（PortfolioCreate 在视图里手动构造，ValidationError 走 ValueError 处理器）。"""
    resp = _create(client, risk_profile='speculative')
    assert resp.status_code == 400
    assert resp.get_json()['error_code'] == 1001


def test_patch_sets_then_clears_risk_profile(client):
    pid = client.post('/api/portfolios/', json={'name': '可清空组合'}).get_json()['data']['id']
    patched = client.patch(f'/api/portfolios/{pid}/', json={'risk_profile': 'conservative'})
    assert patched.status_code == 200, patched.get_json()
    assert patched.get_json()['data']['risk_profile'] == 'conservative'

    # 显式传 null = 取消设置（与「没传这个字段」不同）
    cleared = client.patch(f'/api/portfolios/{pid}/', json={'risk_profile': None})
    assert cleared.status_code == 200
    assert cleared.get_json()['data']['risk_profile'] is None


def test_patch_without_risk_profile_keeps_existing_value(client):
    pid = client.post('/api/portfolios/', json={'name': '保持组合', 'risk_profile': 'balanced'}).get_json()['data'][
        'id'
    ]
    resp = client.patch(f'/api/portfolios/{pid}/', json={'description': '只改描述'})
    assert resp.status_code == 200
    assert resp.get_json()['data']['risk_profile'] == 'balanced'


def test_patch_rejects_unknown_risk_profile(client):
    pid = client.post('/api/portfolios/', json={'name': '非法偏好组合'}).get_json()['data']['id']
    resp = client.patch(f'/api/portfolios/{pid}/', json={'risk_profile': 'yolo'})
    assert resp.status_code == 400
