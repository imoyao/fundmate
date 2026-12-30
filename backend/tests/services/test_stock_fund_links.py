# -*- coding: utf-8 -*-
"""股票 → 持股基金（#2504 层 4）：按需取 + 缓存 + 降级（`services/stock/stock_fund_links.py`）。

不联网：东财取数函数 `fetch_stock_fund_holders` 全部 monkeypatch。
"""

from datetime import datetime, timedelta

import app.services.stock.stock_fund_links as sfl
from app.domains.funds.models import ChannelLink
from app.domains.securities.models import Security
from app.services.adapters.eastmoney_fund_holders import _parse_holder, _quarter_ends

STOCK = 'SH990010'


def _seed_stock(db, symbol=STOCK):
    db.add(Security(symbol=symbol, name='测试股票', market='CN_A', type='stock'))
    db.commit()


def _holders(*pairs):
    return {
        'report_date': '2026-06-30',
        'stock_name': '测试股票',
        'holders': [{'fund_code': c, 'fund_name': n, 'ratio': 1.0, 'market_value': 1.0} for c, n in pairs],
    }


def test_ensure_writes_prefixed_stock_links_and_caches(db, monkeypatch):
    _seed_stock(db)
    calls = []

    def fake(code, **kw):
        calls.append((code, kw))
        return _holders(('880001', '甲基金'), ('880002', '乙基金'))

    monkeypatch.setattr(sfl, 'fetch_stock_fund_holders', fake)

    rows = sfl.ensure_stock_fund_links(db, STOCK)
    assert [r.to_symbol for r in rows] == ['880001', '880002']
    assert all(r.from_symbol == STOCK and r.source == 'ondemand' for r in rows)
    assert all(r.link_type == 'stock_fund' for r in rows)

    # 缓存新鲜：再次调用不重复请求上游
    sfl.ensure_stock_fund_links(db, STOCK)
    assert len(calls) == 1
    assert calls[0][0] == '990010'


def test_bare_code_resolves_via_securities(db, monkeypatch):
    _seed_stock(db)
    monkeypatch.setattr(sfl, 'fetch_stock_fund_holders', lambda code, **kw: _holders(('880011', '甲基金')))
    rows = sfl.ensure_stock_fund_links(db, '990010')
    assert [r.to_symbol for r in rows] == ['880011']


def test_stale_cache_refetches(db, monkeypatch):
    _seed_stock(db)
    responses = iter([_holders(('880021', '旧基金')), _holders(('880022', '新基金'))])
    calls = []

    def fake(code, **kw):
        calls.append(code)
        return next(responses)

    monkeypatch.setattr(sfl, 'fetch_stock_fund_holders', fake)
    sfl.ensure_stock_fund_links(db, STOCK)
    old = datetime.now() - timedelta(days=sfl.CACHE_TTL_DAYS + 1)
    db.query(ChannelLink).filter(ChannelLink.link_type == 'stock_fund').update({'updated_at': old})
    db.commit()

    rows = sfl.ensure_stock_fund_links(db, STOCK)
    assert len(calls) == 2
    assert [r.to_symbol for r in rows] == ['880022']


def test_upstream_failure_degrades_to_stale_cache_then_empty(db, monkeypatch):
    _seed_stock(db)
    monkeypatch.setattr(sfl, 'fetch_stock_fund_holders', lambda code, **kw: _holders(('880031', '旧基金')))
    sfl.ensure_stock_fund_links(db, STOCK)
    db.query(ChannelLink).filter(ChannelLink.link_type == 'stock_fund').update(
        {'updated_at': datetime.now() - timedelta(days=sfl.CACHE_TTL_DAYS + 1)}
    )
    db.commit()

    monkeypatch.setattr(sfl, 'fetch_stock_fund_holders', lambda code, **kw: None)
    rows = sfl.ensure_stock_fund_links(db, STOCK)
    assert [r.to_symbol for r in rows] == ['880031']  # 上游挂了 → 用旧缓存，不清空

    # 无缓存 + 上游失败 → 空列表（前端降级 —），不是抛错
    assert sfl.ensure_stock_fund_links(db, 'SH990019') == []


def test_empty_holders_negative_cached(db, monkeypatch):
    _seed_stock(db, 'SH990018')
    calls = []

    def fake(code, **kw):
        calls.append(code)
        return {'report_date': None, 'stock_name': None, 'holders': []}

    monkeypatch.setattr(sfl, 'fetch_stock_fund_holders', fake)
    assert sfl.ensure_stock_fund_links(db, 'SH990018') == []
    assert sfl.ensure_stock_fund_links(db, 'SH990018') == []
    assert len(calls) == 1


def test_etf_peer_codes_recognises_etf(db):
    db.add(Security(symbol='SH510300', name='沪深300ETF', market='CN_A', type='etf'))
    db.add(Security(symbol='SH880041', name='普通基金代码不是证券', market='CN_A', type='stock'))
    db.commit()
    assert sfl.etf_peer_codes(db, ['510300', '880041']) == {'510300'}


def test_adapter_helpers_parse_holder_and_quarter_ends():
    assert _parse_holder({'HOLDER_CODE': '880001', 'HOLDER_NAME': '甲基金', 'NETASSET_RATIO': 1.5}) == {
        'fund_code': '880001',
        'fund_name': '甲基金',
        'ratio': 1.5,
        'market_value': None,
    }
    assert _parse_holder({'HOLDER_CODE': '10016801', 'HOLDER_NAME': '非基金'}) is None  # 8 位非基金代码
    assert _quarter_ends(today=datetime(2026, 12, 26).date(), count=3) == [
        '2026-09-30',
        '2026-06-30',
        '2026-03-31',
    ]
