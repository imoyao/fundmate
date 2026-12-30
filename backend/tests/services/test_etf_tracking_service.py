# -*- coding: utf-8 -*-
"""#1944 ETF 跟踪偏离服务 + /api/products/etf-tracking/ 端点。

重点覆盖：
1. 无指数↔ETF 关联记录 → 整块 ``available=false`` + ``reason``（覆盖率边界，不编数）；
2. 有数据时三层拆解可用，三层可加；缺费率 → 费率拖累/残差 null；
3. 折溢价率可用；缺失 → null + reason；
4. 外部源不外呼（净值 / 日线 / 费率全部 monkeypatch，缓存注入 tmp_path）。
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, timedelta

import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.domains.funds.models import ChannelLink
from app.domains.indices.models import IndexCatalog
from app.services.etf import etf_tracking_service as ets
from app.services.index import index_metrics as im

TRACKING_URL = '/api/products/etf-tracking/'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(ets, '_CACHE', CacheService(namespace='test_etf_tracking', file_dir=tmp_path))
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_csindex', lambda code, **k: [])
    monkeypatch.setattr(im.direct_feeds, 'fetch_daily_tencent', lambda symbol, **k: [])
    monkeypatch.setattr(ets, 'fetch_etf_nav_frame', lambda code, **k: ([], None))
    monkeypatch.setattr(ets, '_price_points', lambda code: [])
    monkeypatch.setattr(ets, '_annual_fee_pct', lambda db, code: None)
    yield


def _seed_catalog(code='000300', exchange='SH'):
    with closing(market_session_factory()()) as db:
        row = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first()
        if row is None:
            db.add(IndexCatalog(index_code=code, name='沪深300', source='csindex', exchange=exchange))
        db.commit()


def _seed_link(etf='510300', index='000300'):
    with closing(market_session_factory()()) as db:
        exists = (
            db.query(ChannelLink).filter(ChannelLink.link_type == 'index_etf', ChannelLink.to_symbol == etf).first()
        )
        if exists is None:
            db.add(
                ChannelLink(
                    link_type='index_etf',
                    from_symbol=index,
                    to_symbol=etf,
                    from_name='沪深300',
                    to_name='沪深300ETF',
                )
            )
        db.commit()


def _growth_rows(n=300):
    start = date(2025, 1, 2)
    return [(start + timedelta(days=i), 0.04) for i in range(n)]


def _price_rows(n=300, start_value=100.0):
    start = date(2025, 1, 2)
    value = start_value
    out = []
    for i in range(n):
        value *= 1.0004
        out.append((start + timedelta(days=i), round(value, 4)))
    return out


class TestDegrade:
    def test_no_link_unavailable(self, client, db):
        _seed_catalog()
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['tracking']['available'] is False
        assert '关联' in data['tracking']['reason']
        assert data['premium']['available'] is False

    def test_missing_symbol_422(self, client, db):
        resp = client.get(TRACKING_URL)
        assert resp.status_code == 422
        assert resp.get_json()['error_code'] == 1001


class TestWithData:
    def test_three_layers_with_fee(self, client, db, monkeypatch):
        _seed_catalog()
        _seed_link()
        monkeypatch.setattr(
            ets, 'fetch_etf_nav_frame', lambda code, **k: (_growth_rows(), (date(2026, 12, 22), 4.0348))
        )
        monkeypatch.setattr(ets, '_price_points', lambda code: _price_rows())
        monkeypatch.setattr(ets, '_index_points', lambda db, code, ex: _price_rows())
        monkeypatch.setattr(ets, '_annual_fee_pct', lambda db, code: 0.6)
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        data = resp.get_json()['data']
        assert data['tracking']['available'] is True
        assert data['tracking']['fee_drag_pp'] is not None
        assert data['tracking']['residual_pp'] is not None
        assert data['tracking']['total_deviation_pp'] is not None
        # 三层可加
        parts = data['tracking']['fee_drag_pp'] + data['tracking']['residual_pp'] + data['tracking']['premium_noise_pp']
        assert abs(parts - data['tracking']['total_deviation_pp']) <= 0.05
        assert data['premium']['available'] is True

    def test_missing_fee_degrades_only_fee_layers(self, client, db, monkeypatch):
        _seed_catalog()
        _seed_link()
        monkeypatch.setattr(
            ets, 'fetch_etf_nav_frame', lambda code, **k: (_growth_rows(), (date(2026, 12, 22), 4.0348))
        )
        monkeypatch.setattr(ets, '_index_points', lambda db, code, ex: _price_rows())
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        data = resp.get_json()['data']
        assert data['tracking']['available'] is True
        assert data['tracking']['fee_drag_pp'] is None
        assert data['tracking']['residual_pp'] is None

    def test_premium_uses_real_unit_nav_not_normalized_chain(self, client, db, monkeypatch):
        """折溢价率必须用实际单位净值：拿归一化净值链（起点 1.0）算会得 300% 这种荒唐数。"""
        _seed_catalog()
        _seed_link()
        monkeypatch.setattr(ets, 'fetch_etf_nav_frame', lambda code, **k: (_growth_rows(), (date(2026, 12, 22), 4.0)))
        # 场内价 4.03 附近（与单位净值同尺度）；若误用归一化链（末值 ~0.9）会得 300%+
        monkeypatch.setattr(ets, '_price_points', lambda code: _price_rows(start_value=3.9))
        monkeypatch.setattr(ets, '_index_points', lambda db, code, ex: _price_rows())
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        data = resp.get_json()['data']
        assert data['premium']['nav'] == 4.0
        assert -20 < data['premium']['premium_pct'] < 20

    def test_feeder_fee_gap_when_linked_and_fees_complete(self, client, db, monkeypatch):
        """联接层损耗：联接基金 vs ETF 年化费率差（三项齐全才算）。"""
        from app.domains.funds.models import ChannelLink, FeeRatio

        _seed_catalog()
        _seed_link()
        with closing(market_session_factory()()) as db2:
            if (
                db2.query(ChannelLink)
                .filter(ChannelLink.link_type == 'etf_feeder', ChannelLink.from_symbol == '510300')
                .first()
                is None
            ):
                db2.add(
                    ChannelLink(
                        link_type='etf_feeder',
                        from_symbol='510300',
                        to_symbol='000051',
                        from_name='沪深300ETF',
                        to_name='沪深300ETF联接A',
                    )
                )
            for fee_type, rate in (('management', 0.005), ('custody', 0.001), ('sales_service', 0.004)):
                db2.add(FeeRatio(fund_code='000051', fee_type=fee_type, rate=rate))
            db2.commit()
        monkeypatch.setattr(ets, '_annual_fee_pct', lambda db, code: 0.6)
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        feeder = resp.get_json()['data']['feeder']
        assert feeder['available'] is True
        assert feeder['feeder_code'] == '000051'
        # 联接 1.0% − ETF 0.6% = 0.4pp
        assert abs(feeder['fee_gap_pp'] - 0.4) < 1e-6

    def test_feeder_unavailable_when_fee_missing(self, client, db):
        """费率缺项（只写了管理费）→ 不可用 + 原因，不补 0。"""
        from app.domains.funds.models import ChannelLink, FeeRatio

        _seed_catalog()
        _seed_link()
        with closing(market_session_factory()()) as db2:
            if (
                db2.query(ChannelLink)
                .filter(ChannelLink.link_type == 'etf_feeder', ChannelLink.from_symbol == '510300')
                .first()
                is None
            ):
                db2.add(ChannelLink(link_type='etf_feeder', from_symbol='510300', to_symbol='000052'))
            db2.add(FeeRatio(fund_code='000052', fee_type='management', rate=0.005))
            db2.commit()
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        feeder = resp.get_json()['data']['feeder']
        assert feeder['available'] is False
        assert feeder['fee_gap_pp'] is None

    def test_insufficient_series_unavailable(self, client, db, monkeypatch):
        _seed_catalog()
        _seed_link()
        monkeypatch.setattr(ets, 'fetch_etf_nav_frame', lambda code, **k: (_growth_rows(n=10), None))
        monkeypatch.setattr(ets, '_index_points', lambda db, code, ex: _price_rows())
        resp = client.get(TRACKING_URL, query_string={'symbol': '510300'})
        data = resp.get_json()['data']
        assert data['tracking']['available'] is False
        assert '共同交易日' in data['tracking']['reason']
