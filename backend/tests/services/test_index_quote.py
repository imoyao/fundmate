# -*- coding: utf-8 -*-
"""指数自选行价格链路（#3817 P3）。

背景：自选行的「最新价 / 涨跌幅」按 **symbol 原样**查 `price_history` / `daily_worth`，
而指数点位在 `index_daily` 存**数据源原生形态**（`000300.SH` / `881001.WI`）——
两条链路都查不到，万得指数加进自选后恒显示 `—`。

覆盖：形态映射（同命名空间 / 不跨交易所）、涨跌幅来自同码最近两根、无数据不编数、
`compute_latest_quote` 端到端接上、批量预取（BatchContext）同口径。
"""

from datetime import date, timedelta

from app.domains.indices.models import IndexDaily
from app.services.index.index_quote import fetch_index_quotes, index_daily_candidates
from app.services.watchlist.watchlist_service import compute_latest_quote

D1 = date(2026, 12, 18)
D0 = date(2026, 12, 17)


class TestCandidateMapping:
    def test_exchange_index_shares_namespace(self):
        assert index_daily_candidates('SH000300') == ['000300.SH']
        assert index_daily_candidates('SZ399006') == ['399006.SZ']

    def test_csi_and_cni_namespace(self):
        assert index_daily_candidates('CSI930950') == ['930950.CSI']
        assert index_daily_candidates('CNI399303') == ['399303.CNI']

    def test_wind_bare_code_maps_to_wi(self):
        assert index_daily_candidates('881001') == ['881001.WI']

    def test_does_not_cross_exchange_namespace(self):
        """**不跨交易所回退**：`SZ000001` 是平安银行，`000001.SH` 是上证指数。

        跨侧回退会把个股行显示成上证指数的点位——撞号最贵的形态（同 #1497）。
        """
        assert index_daily_candidates('SZ000001') == []
        assert index_daily_candidates('SH600519') == []  # 个股码段不是指数
        assert index_daily_candidates('SH399001') == []  # 深市指数字段不属沪市

    def test_non_index_symbols_yield_no_candidate(self):
        assert index_daily_candidates('110011') == []  # 场外基金码（不猜 .WI）
        assert index_daily_candidates('HK00700') == []
        assert index_daily_candidates('MGR_abc') == []
        assert index_daily_candidates('') == []

    def test_overseas_namespace(self):
        """境外指数（#3851）：前缀 + 字母基准码 ↔ `index_daily` 的 `.HK/.US/…` 后缀。"""
        assert index_daily_candidates('HKHSI') == ['HSI.HK']
        assert index_daily_candidates('JPN225') == ['N225.JP']
        assert index_daily_candidates('UKFTSE') == ['FTSE.UK']
        assert index_daily_candidates('DEGDAXI') == ['GDAXI.DE']
        assert index_daily_candidates('FRFCHI') == ['FCHI.FR']
        assert index_daily_candidates('USSPX') == ['SPX.US']
        assert index_daily_candidates('USNDX') == ['NDX.US']

    def test_overseas_letters_only_guard(self):
        """`HK00700` 是港股个股：字母判断挡住它，避免拿个股去查指数表（撞号）。"""
        assert index_daily_candidates('HK00700') == []
        assert index_daily_candidates('HK00001') == []


class TestOverseasConfigConsistency:
    """三处清单必须同口径：名录（搜得到）↔ 行情轨（有价）↔ 映射（能对上）。

    任何一个漏项都会造出「搜得到但没价」或「有价但搜不到」的半截功能，
    而这不会让任何测试变红——除非这里锁住。
    """

    def test_catalog_matches_daily_targets(self):
        from app.services.sync.jobs.index_catalog_job import OVERSEAS_INDEX_CATALOG
        from app.services.sync.jobs.index_daily_job import OVERSEAS_INDEX_TARGETS

        catalog_codes = {code for code, _n, _ex in OVERSEAS_INDEX_CATALOG}
        target_codes = {code.rsplit('.', 1)[0] for code, _n in OVERSEAS_INDEX_TARGETS}
        assert catalog_codes == target_codes

    def test_every_target_has_secid_and_symbol_maps(self):
        from app.services.sync.jobs.index_catalog_job import OVERSEAS_INDEX_CATALOG
        from app.services.sync.jobs.index_daily_job import OVERSEAS_EM_SECID, OVERSEAS_INDEX_TARGETS

        assert {c for c, _n in OVERSEAS_INDEX_TARGETS} == set(OVERSEAS_EM_SECID)
        for code, _name, exchange in OVERSEAS_INDEX_CATALOG:
            symbol = f'{exchange}{code}'
            assert index_daily_candidates(symbol) == [f'{code}.{exchange}'], symbol


class TestFetchIndexQuotes:
    def _seed(self, db, code, closes):
        for i, c in enumerate(closes):
            db.add(IndexDaily(index_code=code, trade_date=D0 - timedelta(days=i), close=c, source='tencent'))
        db.commit()

    def test_quote_shape_matches_compute_latest_quote(self, db):
        # 由旧到新：100 → 110（最新）
        self._seed(db, '000300.SH', [110.0, 100.0])
        quote = fetch_index_quotes(db, ['SH000300'])['SH000300']
        assert set(quote) == {'trade_date', 'close', 'change_pct', 'prev_close'}
        assert float(quote['close']) == 110.0
        assert float(quote['prev_close']) == 100.0
        assert quote['change_pct'] == 10.0
        assert quote['trade_date'] == D0

    def test_wind_index_hits_via_wi(self, db):
        self._seed(db, '881001.WI', [5000.0, 4900.0])
        quote = fetch_index_quotes(db, ['881001'])['881001']
        assert float(quote['close']) == 5000.0

    def test_single_point_yields_no_change_pct(self, db):
        self._seed(db, '930950.CSI', [1234.5])
        quote = fetch_index_quotes(db, ['CSI930950'])['CSI930950']
        assert quote['close'] == 1234.5
        assert quote['change_pct'] is None

    def test_missing_index_returns_empty_not_fake(self, db):
        assert fetch_index_quotes(db, ['SH000300']) == {}

    def test_compute_latest_quote_serves_index_rows(self, db):
        """端到端：自选行取价的唯一入口现在能把指数行接上（此前恒 None）。"""
        self._seed(db, '000300.SH', [4100.0, 4000.0])
        quote = compute_latest_quote(db, 'SH000300')
        assert quote is not None and quote['change_pct'] == 2.5

    def test_stock_row_not_hijacked_by_index_daily(self, db):
        """个股 symbol 不得被同名指数行劫持：两边码空间不同，串了就是错价。"""
        self._seed(db, '000001.SH', [3600.0, 3500.0])
        assert compute_latest_quote(db, 'SZ000001') is None
