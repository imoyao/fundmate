# -*- coding: utf-8 -*-
"""指数名录浏览 / 兜底行情接口（#3854）：`/api/products/index-catalog/` 与 `/index-quotes/`。

覆盖：空 q 也出结果且核心置顶、按名称/前缀码筛、行情码按命名空间给（给不出就空串）、
分页 has_more、兜底行情只来自库内 `index_daily`（无数据不编）。
"""

from datetime import date, timedelta

from app.domains.indices.models import IndexCatalog, IndexDaily
from app.services.index.index_catalog_api import list_index_catalog, quote_codes, symbol_of


def _catalog(db, **kw):
    db.add(IndexCatalog(**kw))
    db.commit()


class _Row:
    """轻量替身：只带 quote_codes / symbol_of 需要的两个字段。"""

    def __init__(self, index_code, exchange=None):
        self.index_code = index_code
        self.exchange = exchange


class TestSymbolAndQuoteCodes:
    def test_exchange_namespace(self):
        assert symbol_of(_Row('000300', 'SH')) == 'SH000300'
        assert symbol_of(_Row('930950', 'CSI')) == 'CSI930950'
        assert symbol_of(_Row('HSI', 'HK')) == 'HKHSI'
        assert symbol_of(_Row('881001', None)) == '881001'

    def test_quote_codes_by_namespace(self):
        assert quote_codes(_Row('000300', 'SH')) == {'tencent_code': 'sh000300', 'em_secid': '1.000300'}
        assert quote_codes(_Row('399001', 'SZ')) == {'tencent_code': 'sz399001', 'em_secid': '0.399001'}
        assert quote_codes(_Row('930950', 'CSI')) == {'tencent_code': '', 'em_secid': '2.930950'}
        assert quote_codes(_Row('399303', 'CNI')) == {'tencent_code': '', 'em_secid': '0.399303'}
        assert quote_codes(_Row('HSI', 'HK')) == {'tencent_code': '', 'em_secid': '100.HSI'}
        # 万得系无公开实时码：留空，别编一个
        assert quote_codes(_Row('881001', None)) == {'tencent_code': '', 'em_secid': ''}


class TestCatalogEndpoint:
    def test_empty_q_returns_core_first(self, client, db):
        _catalog(db, index_code='000905', name='中证500', exchange='SH')
        _catalog(db, index_code='000300', name='沪深300', exchange='SH', is_core=True, core_rank=1)
        _catalog(db, index_code='399001', name='深证成指', exchange='SZ')

        body = client.get('/api/products/index-catalog/').get_json()['data']
        assert body['total'] == 3
        assert body['items'][0]['symbol'] == 'SH000300'  # 核心置顶
        assert body['items'][0]['quote']['tencent_code'] == 'sh000300'
        assert body['has_more'] is False

    def test_search_by_name_and_prefixed_code(self, client, db):
        _catalog(db, index_code='000300', name='沪深300', exchange='SH')
        _catalog(db, index_code='HSI', name='恒生指数', exchange='HK')
        _catalog(db, index_code='931151', name='光伏产业', exchange='CSI')

        by_name = client.get('/api/products/index-catalog/', query_string={'q': '恒生'}).get_json()['data']
        assert [i['symbol'] for i in by_name['items']] == ['HKHSI']
        by_code = client.get('/api/products/index-catalog/', query_string={'q': 'CSI931151'}).get_json()['data']
        assert [i['symbol'] for i in by_code['items']] == ['CSI931151']

    def test_pagination(self, db):
        for i in range(5):
            _catalog(db, index_code=f'93000{i}', name=f'测试指数{i}', exchange='CSI')
        first = list_index_catalog(db, page=1, page_size=2)
        assert len(first['items']) == 2 and first['has_more'] is True
        last = list_index_catalog(db, page=3, page_size=2)
        assert len(last['items']) == 1 and last['has_more'] is False

    def test_page_size_capped(self, db):
        _catalog(db, index_code='000300', name='沪深300', exchange='SH')
        assert list_index_catalog(db, page_size=9999)['page_size'] == 200

    def test_core_only(self, client, db):
        """默认候选池（配置页首屏）只要核心指数，不含数千条长尾。"""
        _catalog(db, index_code='000300', name='沪深300', exchange='SH', is_core=True, core_rank=1)
        _catalog(db, index_code='000905', name='中证500', exchange='SH')

        body = client.get('/api/products/index-catalog/', query_string={'core': 'true'}).get_json()['data']
        assert [i['symbol'] for i in body['items']] == ['SH000300']
        assert body['total'] == 1


class TestQuotesEndpoint:
    def _seed(self, db, code, closes):
        base = date(2026, 12, 18)
        for i, c in enumerate(closes):
            db.add(IndexDaily(index_code=code, trade_date=base - timedelta(days=i), close=c, source='eastmoney'))
        db.commit()

    def test_returns_close_and_change(self, client, db):
        # 由旧到新：100 → 110（最新）
        self._seed(db, 'HSI.HK', [110.0, 100.0])
        body = client.get('/api/products/index-quotes/', query_string={'symbols': 'HKHSI'}).get_json()['data']
        assert body['HKHSI']['close'] == 110.0
        assert body['HKHSI']['change_pct'] == 10.0
        assert body['HKHSI']['trade_date'] == '2026-12-18'

    def test_unknown_symbol_not_invented(self, client, db):
        body = client.get('/api/products/index-quotes/', query_string={'symbols': 'HKHSI,SH999999'}).get_json()['data']
        assert body == {}

    def test_empty_symbols(self, client, db):
        assert client.get('/api/products/index-quotes/').get_json()['data'] == {}
