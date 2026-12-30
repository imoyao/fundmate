# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/12/25
# File : test_manager_symbol_lowercase.py
"""`#4060` 经理详情页链接编码统一小写（兼容旧大写链接）。

验收三条：
1. 新生成的经理身份（resolve 出口 / 自选写入）为 `MGR_<小写哈希>`，保留 MGR_ 前缀；
2. 大写与小写入参解析到同一身份；
3. 存量大写自选行仍可正常打开（in_watchlist=True），不产生身份分裂。
"""

from contextlib import closing

import pytest

import app.core.db_factory as db_factory
from app.domains.funds.models import Manager
from app.domains.watchlist.models import WatchlistItem
from app.services.common.manager_symbol import manager_symbol
from app.services.watchlist.watchlist_service import lookup_manager, normalize_and_infer_venue

RESOLVE_URL = '/api/products/resolve/'
MGR_CODE = '98ce0328fff1'
MGR_SYMBOL = f'MGR_{MGR_CODE}'
MGR_UPPER = 'MGR_98CE0328FFF1'


@pytest.fixture(autouse=True)
def _isolate_manager_rows(client):
    """按本用例的经理码清理 user / market 域行，避免跨用例残留串味。"""
    with closing(db_factory.user_session_factory()()) as db:
        db.query(WatchlistItem).filter(WatchlistItem.symbol.in_((MGR_SYMBOL, MGR_UPPER))).delete()
        db.commit()
    with closing(db_factory.market_session_factory()()) as db:
        db.query(Manager).filter(Manager.mgr_code == MGR_CODE).delete()
        db.commit()
    yield
    with closing(db_factory.user_session_factory()()) as db:
        db.query(WatchlistItem).filter(WatchlistItem.symbol.in_((MGR_SYMBOL, MGR_UPPER))).delete()
        db.commit()


def _seed_manager(client):
    with closing(db_factory.market_session_factory()()) as db:
        if db.query(Manager.id).filter(Manager.mgr_code == MGR_CODE).first() is None:
            db.add(Manager(mgr_code=MGR_CODE, name='梁辰'))
            db.commit()


def _seed_watchlist(symbol):
    with closing(db_factory.user_session_factory()()) as db:
        db.add(
            WatchlistItem(
                family_id=1,
                symbol=symbol,
                asset_type='manager',
                market='',
                venue='',
                status='WATCHING',
            )
        )
        db.commit()


def test_manager_symbol_canonical_form():
    assert manager_symbol(MGR_CODE) == MGR_SYMBOL
    assert manager_symbol(MGR_UPPER) == MGR_SYMBOL
    assert manager_symbol('mGr_98CE0328FFF1') == MGR_SYMBOL
    assert manager_symbol('') == ''
    assert manager_symbol(None) == ''
    assert normalize_and_infer_venue(MGR_UPPER, None, 'manager') == {
        'symbol': MGR_SYMBOL,
        'market': '',
        'venue': '',
    }


def test_resolve_returns_lowercase_for_both_input_cases(client):
    """大写与小写入参解析到同一条经理记录，出口 symbol 统一小写。"""
    _seed_manager(client)
    _seed_watchlist(MGR_SYMBOL)

    lower = client.get(RESOLVE_URL, query_string={'symbol': MGR_SYMBOL}, headers={'X-User-Id': '1'})
    upper = client.get(RESOLVE_URL, query_string={'symbol': MGR_UPPER}, headers={'X-User-Id': '1'})

    assert lower.status_code == 200
    assert upper.status_code == 200
    a, b = lower.get_json()['data'], upper.get_json()['data']
    assert a['symbol'] == MGR_SYMBOL
    assert b['symbol'] == MGR_SYMBOL
    assert a['asset_type'] == b['asset_type'] == 'manager'
    assert a['display_name'] == b['display_name'] == '梁辰'
    assert a['in_watchlist'] is True
    assert b['in_watchlist'] is True


def test_legacy_uppercase_watchlist_entry_still_opens(client):
    """存量大写自选行不 404、不丢自选状态，且不产生身份分裂。"""
    _seed_manager(client)
    _seed_watchlist(MGR_UPPER)

    with closing(db_factory.market_session_factory()()) as db:
        assert lookup_manager(MGR_UPPER, db).name == '梁辰'
        assert lookup_manager(MGR_SYMBOL, db).name == '梁辰'

    resp = client.get(RESOLVE_URL, query_string={'symbol': MGR_UPPER}, headers={'X-User-Id': '1'})
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['symbol'] == MGR_SYMBOL
    assert data['asset_type'] == 'manager'
    assert data['display_name'] == '梁辰'
    assert data['in_watchlist'] is True

    # 新建小写自选不得与历史大写行并存（由 create_watchlist_item 大小写不敏感查重兜底）
    dup = client.post(
        '/api/watchlist/items/',
        json={'symbol': MGR_SYMBOL, 'asset_type': 'manager'},
        headers={'X-User-Id': '1'},
    )
    assert dup.status_code != 200
