# -*- coding: utf-8 -*-
"""`GET /api/products/compare/` 端点契约（#1969）。

钉住四件事：**缺参 422 / 人数不在区间 400 / 标的不存在 404 / 正常 200 的信封形状**，
以及「前端 qs 默认 `symbols[0]=a&symbols[1]=b` 写法」必须被收下（否则前端一调就 422）。
"""

from __future__ import annotations

from contextlib import closing

import pytest

from app.core.db_factory import market_session_factory

URL = '/api/products/compare/'


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """端点用例一律不联网：关掉按需回补与指数两路外部取数。"""
    monkeypatch.setenv('FUND_NAV_ON_DEMAND_ENABLED', '0')
    monkeypatch.setattr('app.services.index_local_daily.fetch_daily_series', lambda *_a, **_kw: ([], None))


def _seed_fund(code, name):
    from app.domains.funds.models import Fund

    with closing(market_session_factory()()) as db:
        if db.query(Fund).filter(Fund.fund_code == code).first() is None:
            db.add(Fund(fund_code=code, name=name))
            db.commit()


def test_missing_type_is_422(client):
    resp = client.get(URL, query_string={'symbols': 'a,b'})
    assert resp.status_code == 422


def test_missing_symbols_is_422(client):
    resp = client.get(URL, query_string={'type': 'fund'})
    assert resp.status_code == 422


def test_too_few_symbols_is_400(client):
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': '900101'})
    assert resp.status_code == 400
    assert '至少' in resp.get_json()['message']


def test_too_many_symbols_is_400(client):
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': ','.join(f'9009{i:02d}' for i in range(6))})
    assert resp.status_code == 400
    assert '最多' in resp.get_json()['message']


def test_unknown_symbol_is_404(client):
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': 'no_such_a,no_such_b'})
    assert resp.status_code == 404


def test_ok_envelope_and_indexed_symbols_accepted(client):
    _seed_fund('900501', '端点甲')
    _seed_fund('900502', '端点乙')
    resp = client.get(URL, query_string={'type': 'fund', 'symbols[0]': '900501', 'symbols[1]': '900502'})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['kind'] == 'fund'
    assert data['limits'] == {'min': 2, 'max': 5, 'type': 'fund'}
    assert [c['key'] for c in data['columns']] == ['900501', '900502']
    assert isinstance(data['blocks'], list) and data['blocks']
    assert data['disclaimer']


def test_comma_separated_symbols_accepted(client):
    _seed_fund('900511', '逗号甲')
    _seed_fund('900512', '逗号乙')
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': '900511,900512', 'range': '3M'})
    assert resp.status_code == 200
    assert resp.get_json()['data']['kind'] == 'fund'
