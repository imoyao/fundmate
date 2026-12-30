# -*- coding: utf-8 -*-
"""指数日线按需回填（#3875 P1）：通道映射 + 成本闸门 + 幂等。不联网。"""

from datetime import timedelta

import pytest

from app.core.time_utils import now_shanghai
from app.domains.indices.models import IndexDaily
from app.services.index import index_daily_on_demand as mod
from app.services.index.index_daily_on_demand import channel_for, ensure_index_daily

TODAY = now_shanghai().date()


class TestChannelMapping:
    def test_exchange_indices_use_tencent(self):
        assert channel_for('SH000300') == ('tencent', 'sh000300', '000300.SH')
        assert channel_for('SZ399006') == ('tencent', 'sz399006', '399006.SZ')

    def test_cni_399_goes_tencent_sz(self):
        assert channel_for('CNI399303') == ('tencent', 'sz399303', '399303.CNI')

    def test_cni_98x_has_no_channel(self):
        """国证 98x 段腾讯没有（实测 sz980031 返回 0 行）：跳过，不猜别的代码。"""
        assert channel_for('CNI980031') is None

    def test_csi_goes_official(self):
        assert channel_for('CSI930950') == ('csindex', '930950', '930950.CSI')

    def test_overseas_goes_eastmoney(self):
        assert channel_for('HKHSI') == ('eastmoney', '100.HSI', 'HSI.HK')
        assert channel_for('USSPX') == ('eastmoney', '100.SPX', 'SPX.US')

    def test_wind_and_non_index_have_no_channel(self):
        assert channel_for('881001') is None  # 万得系无公开日线通道（固定清单已覆盖）
        assert channel_for('110011') is None  # 场外基金码
        assert channel_for('HK00700') is None  # 港股个股（撞号防护）
        assert channel_for('') is None


@pytest.fixture
def no_network(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError('本用例不应联网取数')

    monkeypatch.setattr(mod, '_fetch', boom)


class TestEnsureIndexDaily:
    def test_skips_when_data_is_fresh(self, db, no_network):
        db.add(IndexDaily(index_code='000300.SH', trade_date=TODAY, close=1.0, source='tencent'))
        db.commit()
        assert ensure_index_daily(db, ['SH000300']) == 0

    def test_backfills_when_missing(self, db, monkeypatch):
        calls = []

        def fake_fetch(source, arg, start):
            calls.append((source, arg, start))
            return [(TODAY.isoformat(), 3989.07)]

        monkeypatch.setattr(mod, '_fetch', fake_fetch)
        added = ensure_index_daily(db, ['SH000300'])
        db.commit()

        assert added == 1
        assert calls[0][0] == 'tencent' and calls[0][1] == 'sh000300'
        # 首次回填给足窗口（≈800 自然日），不是只拉一天
        assert (TODAY - calls[0][2]).days == mod.BACKFILL_DAYS
        row = db.query(IndexDaily).filter_by(index_code='000300.SH').one()
        assert float(row.close) == 3989.07
        assert row.price_mode == 'raw'

    def test_incremental_window_when_stale(self, db, monkeypatch):
        old = TODAY - timedelta(days=30)
        db.add(IndexDaily(index_code='000300.SH', trade_date=old, close=1.0, source='tencent'))
        db.commit()
        calls = []

        def fake_fetch(source, arg, start):
            calls.append(start)
            return [(TODAY.isoformat(), 2.0)]

        monkeypatch.setattr(mod, '_fetch', fake_fetch)
        assert ensure_index_daily(db, ['SH000300']) == 1
        assert (TODAY - calls[0]).days == mod.INCREMENTAL_DAYS

    def test_idempotent_on_existing_dates(self, db, monkeypatch):
        db.add(IndexDaily(index_code='000300.SH', trade_date=TODAY - timedelta(days=10), close=1.0, source='t'))
        db.commit()
        monkeypatch.setattr(
            mod, '_fetch', lambda *a: [(TODAY.isoformat(), 2.0), ((TODAY - timedelta(days=10)).isoformat(), 9.9)]
        )
        assert ensure_index_daily(db, ['SH000300']) == 1  # 只补缺失那天
        db.commit()
        assert db.query(IndexDaily).filter_by(index_code='000300.SH').count() == 2

    def test_budget_caps_symbols_per_call(self, db, monkeypatch):
        calls = []
        monkeypatch.setattr(mod, '_fetch', lambda source, arg, start: calls.append(arg) or [])
        ensure_index_daily(db, ['SH000300', 'SH000905', 'SH000852', 'SZ399006', 'CSI930950', 'CNI399303', 'HKHSI'])
        assert len(calls) == mod.MAX_SYMBOLS_PER_CALL

    def test_fetch_failure_degrades_silently(self, db, monkeypatch):
        monkeypatch.setattr(mod, '_fetch', lambda *a: [])
        assert ensure_index_daily(db, ['SH000300']) == 0  # 不抛、不编数

    def test_unknown_symbol_is_skipped(self, db, no_network):
        assert ensure_index_daily(db, ['881001', 'no_such']) == 0


class TestEndpointEnsure:
    def test_ensure_param_triggers_backfill(self, client, db, monkeypatch):
        from app.domains.products import index_catalog_views as views

        called = []
        monkeypatch.setattr(views, 'ensure_index_daily', lambda db, symbols: called.append(list(symbols)) or 0)

        client.get('/api/products/index-quotes/', query_string={'symbols': 'SH000300', 'ensure': 'true'})
        assert called == [['SH000300']]

        called.clear()
        client.get('/api/products/index-quotes/', query_string={'symbols': 'SH000300'})
        assert called == []  # 轮询不带 ensure，不打网络
