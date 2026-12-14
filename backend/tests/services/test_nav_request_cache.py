# -*- coding: utf-8 -*-
"""账户列表/详情页：同一请求内净值查询必须复用，禁止逐账户 N+1。

观测点选在 ``NavService.get_latest_navs_with_dates``（而不是更上层的
``get_latest_navs``）——后者正是本次要改的函数，patch 它等于把修复一起 patch 掉。
"""

import pytest

from app.domains.ledgers.models import Ledger
from app.services.nav_service import NavService


@pytest.fixture
def counted_dated(monkeypatch):
    """记录底层净值查询被调用了几轮、每轮查了哪些 code。"""
    calls = []
    real = NavService.get_latest_navs_with_dates

    def counted(db, fund_codes, **kwargs):
        calls.append(tuple(fund_codes))
        return real(db, fund_codes, **kwargs)

    monkeypatch.setattr(NavService, 'get_latest_navs_with_dates', staticmethod(counted))
    return calls


def _seed_fund_ledgers(db, make_position, count=3, symbol='000001'):
    ids = []
    for i in range(count):
        ledger = Ledger(name=f'净值复用账户{i}', ledger_type='fund', family_id=1)
        db.add(ledger)
        db.flush()
        make_position(
            symbol=symbol,
            name='同一只基金',
            ledger_id=ledger.id,
            account_name=ledger.name,
            quantity=100,
            avg_price=1.0,
            current_price=2.0,
            asset_type='fund',
        )
        ids.append(ledger.id)
    return ids


def test_ledger_list_shares_nav_query(client, db, make_position, counted_dated):
    """3 个账户持同一只基金：列表页只应查一次净值，而不是每账户一次。"""
    _seed_fund_ledgers(db, make_position)
    resp = client.get('/api/ledgers/')
    assert resp.status_code == 200
    assert len(counted_dated) == 1, f'期望 1 轮净值查询，实测 {counted_dated}'
    assert resp.get_json()['data']


def test_ledger_summary_shares_nav_query(client, db, make_position, counted_dated):
    """单账户概览内 get_portfolio_stats 与 get_money_fund_stats 应共享同一轮净值查询。"""
    (ledger_id,) = _seed_fund_ledgers(db, make_position, count=1)
    resp = client.get(f'/api/ledgers/{ledger_id}/summary/')
    assert resp.status_code == 200
    assert len(counted_dated) == 1, f'期望 1 轮净值查询，实测 {counted_dated}'


def test_nav_cache_is_request_scoped(client, db, make_position, counted_dated):
    """缓存只在单个请求内有效：第二次 GET 必须重新查库，不能跨请求陈旧。"""
    _seed_fund_ledgers(db, make_position)
    assert client.get('/api/ledgers/').status_code == 200
    first = len(counted_dated)
    assert client.get('/api/ledgers/').status_code == 200
    assert len(counted_dated) == first * 2, f'第二个请求应重新查询，实测 {counted_dated}'


def test_cached_nav_keeps_market_value(client, db, make_position, counted_dated):
    """缓存只省查询，不改市值口径：无 DailyWorth 时仍用 current_price 快照。"""
    ids = _seed_fund_ledgers(db, make_position, count=1)
    resp = client.get(f'/api/ledgers/{ids[0]}/summary/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['total_market_value'] == 200.0
    assert data['position_count'] == 1
