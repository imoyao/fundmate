# -*- coding: utf-8 -*-
"""`GET /api/products/compare/` 契约测试（#1969）。

三条不变量：

1. 缺参 → 422；品类非法 / 人数越界 → 400（带原因，不静默截断）；标的查无此码 → 404；
2. 正常返回「行 × 列」信封：``kind`` / ``limits`` / ``columns`` / ``blocks`` / ``caveats``；
3. 响应里不出现总分 / 胜出项数（D112 合规边界）。
"""

from __future__ import annotations

import pytest

from app.domains.funds.models import Fund

URL = '/api/products/compare/'
CODES = ('910001', '910002')


@pytest.fixture(autouse=True)
def _seed(db):
    """种在路由会话同一库：视图走 ``get_db()``（按表路由），断言的库必须与它一致。"""
    for idx, code in enumerate(CODES):
        if db.query(Fund).filter(Fund.fund_code == code).first() is None:
            db.add(Fund(fund_code=code, name=f'对比契约基金{idx + 1}'))
    db.commit()
    yield


def test_missing_type_returns_422(client):
    resp = client.get(URL, query_string={'symbols': '910001,910002'})
    assert resp.status_code == 422


def test_missing_symbols_returns_422(client):
    resp = client.get(URL, query_string={'type': 'fund'})
    assert resp.status_code == 422


def test_unknown_type_returns_400(client):
    resp = client.get(URL, query_string={'type': 'stock', 'symbols': '910001,910002'})
    assert resp.status_code == 400


def test_too_few_symbols_returns_400(client):
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': '910001'})
    assert resp.status_code == 400


def test_unknown_symbol_returns_404(client):
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': '910001,999999'})
    assert resp.status_code == 404


def test_mutex_scope_params_return_400(client):
    resp = client.get(
        URL,
        query_string={'type': 'fund', 'symbols': '910001,910002', 'ledger_id': 1, 'portfolio_id': 1},
    )
    assert resp.status_code == 400


def test_ok_returns_row_by_column_envelope(client):
    resp = client.get(URL, query_string={'type': 'fund', 'symbols': '910001,910002'})
    assert resp.status_code == 200, resp.get_data(as_text=True)[:500]
    body = resp.get_json()
    assert body['message'] == 'ok'
    data = body['data']
    assert data['kind'] == 'fund'
    assert data['limits'] == {'min': 2, 'max': 5, 'type': 'fund'}
    assert [c['key'] for c in data['columns']] == list(CODES)
    assert isinstance(data['blocks'], list) and data['blocks']
    assert data['disclaimer']
    raw = resp.get_data(as_text=True)
    for banned in ('total_score', 'winner_count'):
        assert banned not in raw


def test_symbols_as_axios_array_style_is_accepted(client):
    """前端 `qs.stringify` 把数组序列化成 `symbols[0]=a&symbols[1]=b`——必须同样吃得下。"""
    resp = client.get(URL + '?type=fund&symbols%5B0%5D=910001&symbols%5B1%5D=910002')
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    data = resp.get_json()['data']
    assert [c['key'] for c in data['columns']] == list(CODES)


def test_symbols_repeated_param_style_is_accepted(client):
    resp = client.get(URL, query_string=[('type', 'fund'), ('symbols', '910001'), ('symbols', '910002')])
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]


def test_trend_endpoint_returns_only_trend(client):
    """切区间增量端点：只返回 trend，不重建 blocks；参数闸门与整页一致。"""
    resp = client.get(
        '/api/products/compare/trend/', query_string={'type': 'fund', 'symbols': '910001,910002', 'range': '3Y'}
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    data = resp.get_json()['data']
    assert data['kind'] == 'fund'
    assert data['range'] == '3Y'
    assert 'trend' in data and 'blocks' not in data
    assert (
        client.get('/api/products/compare/trend/', query_string={'type': 'fund', 'symbols': '910001'}).status_code
        == 400
    )
    assert (
        client.get(
            '/api/products/compare/trend/', query_string={'type': 'fund', 'symbols': '910001,999999'}
        ).status_code
        == 404
    )
