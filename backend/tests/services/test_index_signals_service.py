# -*- coding: utf-8 -*-
"""#1944 指数衍生信号服务 + /api/products/index-signals/ 端点。

重点覆盖：
1. 名录未命中 → 404（与 index-profile / index-returns 同约定）；
2. 缺 10Y 国债 / 缺 PE 基线 / 缺日线 → 逐块 ``available=false`` + ``reason``（不补 0）；
3. 有数据时 ERP / 定投回测 / 回撤位置三块可用，且每块带信封五键；
4. 外部源不外呼：10Y 国债与日线都 monkeypatch，缓存注入 tmp_path。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, timedelta

import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.domains.indices.models import IndexCatalog, IndexValuationBaseline
from app.services.index import index_metrics as im
from app.services.index import index_signals_service as iss

SIGNALS_URL = '/api/products/index-signals/'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(iss, '_CACHE', CacheService(namespace='test_index_signals', file_dir=tmp_path))
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', lambda code, **k: [])
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_tencent', lambda symbol, **k: [])
    monkeypatch.setattr(iss, 'load_cn_10y_series', lambda db, **k: [])
    yield


def _seed_catalog(code='000300', exchange='SH'):
    with closing(market_session_factory()()) as db:
        row = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first()
        if row is None:
            row = IndexCatalog(index_code=code, name='沪深300', source='csindex', exchange=exchange)
            db.add(row)
        db.commit()


def _seed_baselines(code='000300', points=24):
    with closing(market_session_factory()()) as db:
        db.query(IndexValuationBaseline).filter(IndexValuationBaseline.index_code == code).delete()
        today = date.today()
        rows = [
            IndexValuationBaseline(
                index_code=code,
                trade_date=today - timedelta(days=30 * (points - 1 - i)),
                pe_ttm=10.0 + i * 0.5,
                source='lg',
            )
            for i in range(points)
        ]
        db.add_all(rows)
        db.commit()


def _daily_rows(n=400):
    start = date(2025, 1, 1)
    out = []
    value = 100.0
    for i in range(n):
        value *= 1.0004
        out.append(((start + timedelta(days=i)).isoformat(), round(value, 4)))
    return out


class TestEmptyDegrade:
    def test_no_pe_baseline_erp_unavailable(self, client, db):
        _seed_catalog()
        resp = client.get(SIGNALS_URL, query_string={'symbol': '000300'})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['erp']['available'] is False
        assert data['erp']['erp_pct'] is None
        # 每块都带信封五键
        for key in ('available', 'reason', 'source', 'as_of', 'age_note'):
            assert key in data['erp']

    def test_no_yield_erp_unavailable_with_reason(self, client, db):
        _seed_catalog()
        _seed_baselines()
        resp = client.get(SIGNALS_URL, query_string={'symbol': '000300'})
        data = resp.get_json()['data']
        assert data['erp']['available'] is False
        assert '国债' in data['erp']['reason']

    def test_unknown_index_404(self, client, db):
        resp = client.get(SIGNALS_URL, query_string={'symbol': '999999'})
        assert resp.status_code == 404
        assert resp.get_json()['error_code'] == 1002

    def test_missing_symbol_422(self, client, db):
        resp = client.get(SIGNALS_URL)
        assert resp.status_code == 422
        assert resp.get_json()['error_code'] == 1001


class TestWithData:
    def test_erp_available_when_pe_and_yield(self, client, db, monkeypatch):
        _seed_catalog()
        _seed_baselines()
        today = date.today()
        yields = [(today - timedelta(days=i), 2.5) for i in range(800)]
        monkeypatch.setattr(iss, 'load_cn_10y_series', lambda db, **k: sorted(yields))
        resp = client.get(SIGNALS_URL, query_string={'symbol': '000300'})
        data = resp.get_json()['data']
        assert data['erp']['available'] is True
        assert data['erp']['erp_pct'] is not None
        assert data['erp']['percentile'] is not None

    def test_dca_and_drawdown_with_daily(self, client, db, monkeypatch):
        _seed_catalog()
        _seed_baselines(points=24)
        monkeypatch.setattr(
            iss, '_index_daily', lambda db, code, exchange: [(date.fromisoformat(d), c) for d, c in _daily_rows(800)]
        )
        resp = client.get(SIGNALS_URL, query_string={'symbol': '000300'})
        data = resp.get_json()['data']
        assert data['dca_backtest']['available'] is True
        assert data['drawdown_position']['available'] is True
        assert data['drawdown_position']['drawdown_from_high_pct'] is not None
        assert data['disclaimer'] == '客观参考，非投资建议'


class TestTrendPosition:
    def test_trend_position_available_with_daily(self, client, db, monkeypatch):
        _seed_catalog()
        _seed_baselines(points=24)
        monkeypatch.setattr(
            iss,
            '_index_daily',
            lambda db, code, exchange: [(date.fromisoformat(d), c) for d, c in _daily_rows(800)],
        )
        resp = client.get(SIGNALS_URL, query_string={'symbol': '000300'})
        data = resp.get_json()['data']
        block = data['trend_position']
        assert block['available'] is True
        # 单调上涨序列：三档均线偏离都为正
        assert all(row['deviation_pct'] > 0 for row in block['ma'])
        assert set(block['momentum']) == {'m3', 'm6', 'y1'}
        for key in ('available', 'reason', 'source', 'as_of', 'age_note'):
            assert key in block

    def test_trend_position_unavailable_without_daily(self, client, db):
        _seed_catalog()
        resp = client.get(SIGNALS_URL, query_string={'symbol': '000300'})
        block = resp.get_json()['data']['trend_position']
        assert block['available'] is False
        assert block['reason']
        assert all(v is None for v in block['momentum'].values())
        assert all(row['available'] is False for row in block['ma'])
