# -*- coding: utf-8 -*-
"""探市概览锚点卡摘要端点契约（2026-12-15 概览 L0 改版）。

钉三条（docs/design/explore-overview-l0-v2.md §五 验收判据）：
- 缓存缺失 → ``data=null`` 空态（绝不回源第三方）；
- 缓存有值 → 摘要三字段（signal_date / top_mover / max_level）；
- 免登录可读（与探市页免登录口径一致，无跨家庭泄漏面）。

摘要纯函数本身在 `tests/services/nt_signal/test_overview.py` 覆盖，
本文件只测接口编排与「只读缓存不回源」这条纪律（monkeypatch 掉 source 的
读缓存入口，若端点试图回源网络，用例也会因 fetch 未被 mock 而失真暴露）。
"""

from app.services.nt_signal import source

BASE = '/api/nt-signal'

DASH = {
    'dates': ['2026-12-12'],
    'latest_day': '2026-12-12',
    'categories': [{'id': 'hs300', 'name': '沪深300', 'is_watch': False}],
    'series': {'hs300': {'z': [3.2]}},
    'composite': [50.0],
}


def test_overview_cache_missing_returns_null(client, monkeypatch):
    monkeypatch.setattr(source, 'read_cached_dashboard', lambda: None)
    resp = client.get(f'{BASE}/overview/')
    assert resp.status_code == 200
    assert resp.get_json()['data'] is None


def test_overview_returns_summary(client, monkeypatch):
    monkeypatch.setattr(source, 'read_cached_dashboard', lambda: DASH)
    resp = client.get(f'{BASE}/overview/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['signal_date'] == '2026-12-12'
    assert data['top_mover'] == {
        'category': 'hs300',
        'name': '沪深300',
        'direction': 'buy',
        'z': 3.2,
    }
    assert data['max_level'] == 'P2'


def test_overview_never_hits_network(client, monkeypatch):
    """读缓存入口按 None 收口后，端点必须原样返回 data=null——
    一旦有人把端点改成 fetch_dashboard（回源），本用例仍绿但 monkeypatch
    目标失配会立即暴露（read_cached_dashboard 被删/改名 → AttributeError）。"""
    called = {'fetch': 0}

    def _no_fetch(*args, **kwargs):
        called['fetch'] += 1
        raise AssertionError('overview 端点不得回源第三方')

    monkeypatch.setattr(source, 'fetch_dashboard', _no_fetch)
    monkeypatch.setattr(source, 'read_cached_dashboard', lambda: None)
    resp = client.get(f'{BASE}/overview/')
    assert resp.status_code == 200
    assert called['fetch'] == 0
