# -*- coding: utf-8 -*-
"""#1946 财报红旗服务 + /api/stocks/financials/ 端点。

外部取数（东财 datacenter）全部 monkeypatch，不打真实 HTTP；缓存注入 tmp_path 隔离。
"""

from __future__ import annotations

import pytest

from app.core.cache import CacheService
from app.domains.watchlist.models import WatchlistItem
from app.services.stock import stock_financial_service as sfs

URL = '/api/stocks/financials/'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(sfs, '_CACHE', CacheService(namespace='test_fin_financials', file_dir=tmp_path))
    monkeypatch.setattr(sfs.adapter, 'fetch_financials', _fake_fetch)
    monkeypatch.setattr(sfs, '_penetrated_stock_codes', lambda db, family_id: [])
    yield


def _fake_fetch(secucode, timeout=15):
    if secucode != '600519.SH':
        return {'secucode': secucode, 'records': [], 'available': False, 'reason': '该标的暂无财务披露数据'}
    return {
        'secucode': secucode,
        'records': [
            {
                'report_date': '2026-09-30',
                'report_name': '2026三季报',
                'is_annual': False,
                'revenue_yoy_pct': 1.8,
                'net_profit_yoy_pct': -0.25,
                'deducted_net_profit': 6.4e10,
                'roe_pct': 24.47,
                'gross_margin_pct': 89.58,
            },
            {
                'report_date': '2025-12-31',
                'report_name': '2025年报',
                'is_annual': True,
                'operate_cash_flow': 6.1e10,
                'capex': 3.1e9,
                'net_profit': 8.6e10,
                'goodwill': 0.0,
                'parent_equity': 2.4e11,
                'audit_opinion': '标准无保留意见',
            },
        ],
        'available': True,
        'reason': None,
    }


def test_explicit_codes_hit_and_assemble_flags():
    out = sfs.get_stock_financials(None, 1, '600519.SH')
    assert out['count'] == 1
    item = out['items'][0]
    assert item['available'] is True
    assert item['as_of'] == '2026-09-30'
    assert item['latest_report_name'] == '2026三季报'
    assert {i['key'] for i in item['flags']['items']} == {
        'ocf_negative',
        'nco_np_diverge',
        'deducted_loss',
        'goodwill_ratio',
        'growth_gap',
        'audit_opinion',
    }
    assert out['degraded'] is False


def test_unknown_code_is_not_reported_as_no_flags(db):
    out = sfs.get_stock_financials(db, 1, '000858.SZ')
    item = out['items'][0]
    assert item['available'] is False
    assert item['reason'] == '该标的暂无财务披露数据'
    # 全批不可用 ⇒ degraded 显式置位，不能读成「这批票没有红旗」
    assert out['degraded'] is True
    assert out['warning']


def test_bad_codes_rejected():
    with pytest.raises(ValueError, match='没有可识别'):
        sfs.resolve_codes(None, 1, 'ZH012926')
    with pytest.raises(ValueError, match='最多'):
        sfs.resolve_codes(None, 1, ','.join(f'600{i:03d}' for i in range(51)))


def test_default_scope_is_positions_union_watchlist_and_penetration(db, make_position, monkeypatch):
    make_position(symbol='SH600519', name='贵州茅台', asset_type='stock', account_name='财报测试账户')
    db.add(
        WatchlistItem(symbol='SZ000858', name='五粮液', asset_type='stock', family_id=1, market='SZ', venue='EXCHANGE')
    )
    db.commit()
    monkeypatch.setattr(sfs, '_penetrated_stock_codes', lambda db, family_id: ['300750.SZ'])
    codes, truncated = sfs.resolve_codes(db, 1)
    assert codes == ['000858.SZ', '300750.SZ', '600519.SH']
    assert truncated is False


def test_penetration_codes_are_appended_without_infinite_growth(db, make_position):
    make_position(symbol='SH600519', name='贵州茅台', asset_type='stock', account_name='财报测试账户')
    db.commit()
    # 真实穿透（库里无穿透数据 → 空表）不抛错
    codes, truncated = sfs.resolve_codes(db, 1)
    assert '600519.SH' in codes
    assert truncated is False


def test_penetration_failure_does_not_break_target_pool(db, make_position, monkeypatch):
    make_position(symbol='SH600519', name='贵州茅台', asset_type='stock', account_name='财报测试账户')
    db.commit()

    def boom(*a, **k):
        raise RuntimeError('penetration down')

    monkeypatch.setattr('app.services.penetration.build_penetration', boom)
    codes, _ = sfs.resolve_codes(db, 1)
    assert '600519.SH' in codes


def test_endpoint_returns_envelope(client):
    resp = client.get(URL + '?codes=600519.SH')
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body['message'] == 'ok'
    assert body['data']['items'][0]['secucode'] == '600519.SH'


def test_endpoint_rejects_invalid_codes(client):
    resp = client.get(URL + '?codes=ZH012926')
    assert resp.status_code == 400
    assert resp.get_json()['error_code'] == 1001


def test_endpoint_empty_scope_returns_empty_items(client):
    resp = client.get(URL)
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['items'] == []
    assert data['count'] == 0
    assert data['degraded'] is False


def test_cache_prevents_second_upstream_call(monkeypatch):
    calls = []

    def counting(secucode, timeout=15):
        calls.append(secucode)
        return _fake_fetch(secucode, timeout)

    monkeypatch.setattr(sfs.adapter, 'fetch_financials', counting)
    sfs.get_stock_financials(None, 1, '600519.SH')
    sfs.get_stock_financials(None, 1, '600519.SH')
    assert len(calls) == 1
