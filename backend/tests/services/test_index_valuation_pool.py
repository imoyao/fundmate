# -*- coding: utf-8 -*-
"""指数估值目标池（#3804）：宽基 / 申万一级之外的「触达 ∪ 核心池」。

钉住三条硬约束（AGENTS「数据策略」第 3 条）：
1. **空池 = 跳过**，绝不退化成「全市场」；
2. **触达口径** = 持仓 ∪ 自选里的指数本身 + ETF 经 ``channel_links`` 反查的跟踪指数；
3. **上限** ``MAX_TOUCH_INDICES`` 生效且结果可复现（排序后截断）。
"""

from contextlib import closing

import pytest

from app.core.db_factory import market_session_factory
from app.domains.funds.models import ChannelLink
from app.domains.indices.models import IndexCatalog
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem
from app.services.index import index_valuation_pool as pool


def _seed_holding(db, symbol, asset_type='etf'):
    db.add(Position(symbol=symbol, symbol_norm=f'EXCHANGE:{symbol}', name=symbol, asset_type=asset_type))
    db.commit()


def _seed_watchlist(db, symbol, asset_type='index'):
    db.add(WatchlistItem(symbol=symbol, name=symbol, market='SH', asset_type=asset_type, venue='EXCHANGE'))
    db.commit()


def _seed_catalog(db, code, name):
    db.add(IndexCatalog(index_code=code, name=name, source='csindex'))
    db.commit()


def _seed_link(db, index_code, etf_code):
    db.add(ChannelLink(link_type='index_etf', from_symbol=index_code, to_symbol=etf_code, source='auto'))
    db.commit()


@pytest.fixture
def market_db():
    with closing(market_session_factory()()) as session:
        yield session


# ── 空池：不退化全量 ─────────────────────────────────────────────────


def test_empty_pool_never_falls_back_to_full_market(market_db):
    """名录里躺着几百个指数、用户什么都没持有没关注 ⇒ 池必须为空。

    这是本卡最容易写歪的一处：``codes or 全表`` 一旦写成默认值，每日请求量就从
    「用户触达」变成「全市场」，且**不会报错**——只是悄悄多打几千次上游。
    """
    for i in range(50):
        _seed_catalog(market_db, f'9300{i:02d}', f'主题{i}')

    assert pool.collect_touched_index_codes(market_db) == []


def test_none_session_means_no_touch(market_db):
    """没有可读会话 = 没有触达（不是「取全部」）。"""
    assert pool.collect_touched_index_codes(None) == []


def test_targets_without_touch_are_base_plus_core_pool(market_db):
    """无触达时只剩下「调用方给的基准名 + 代码内核心池」，且核心池带名字。"""
    base = {'000300.SH': '沪深300'}

    entities, names = pool.resolve_index_valuation_targets(market_db, base)

    assert entities[0] == '000300.SH'
    assert set(pool.THEME_INDEX_CORE_POOL) <= set(entities)
    assert names['931151'] == pool.THEME_INDEX_CORE_POOL['931151']


# ── 触达：指数本身 + ETF 跟踪指数 ─────────────────────────────────────


def test_watchlist_index_is_touched_directly(market_db):
    _seed_catalog(market_db, '000905', '中证500')
    _seed_watchlist(market_db, 'SH000905')

    assert pool.collect_touched_index_codes(market_db) == ['000905']


def test_etf_holding_maps_to_tracking_index(market_db):
    """持仓只有 ETF 时，经 ``channel_links(index_etf)`` 反查跟踪指数。"""
    _seed_catalog(market_db, '931151', '光伏产业')
    _seed_holding(market_db, 'SZ159857')
    _seed_link(market_db, '931151', '159857')

    assert pool.collect_touched_index_codes(market_db) == ['931151']


def test_unknown_etf_is_not_guessed(market_db):
    """没有 index_etf 关联的 ETF（跨境/商品，跟踪标的不在名录，#1419）⇒ 不入选。"""
    _seed_holding(market_db, 'SZ159941')

    assert pool.collect_touched_index_codes(market_db) == []


def test_targets_dedupe_core_pool_and_touch(market_db):
    """同一代码既在核心池又被持有 ⇒ 只请求一次（上游按问句解析，重复只是多耗往返）。"""
    _seed_holding(market_db, 'SZ159857')
    _seed_link(market_db, '931151', '159857')

    entities, _names = pool.resolve_index_valuation_targets(market_db, {'000300.SH': '沪深300'})

    assert entities.count('931151') == 1


# ── 上限 ─────────────────────────────────────────────────────────────


def test_touch_pool_is_capped_and_reproducible(market_db):
    for i in range(pool.MAX_TOUCH_INDICES + 7):
        code = f'9301{i:02d}'
        _seed_catalog(market_db, code, f'主题{i}')
        _seed_watchlist(market_db, f'SH{code}')

    first = pool.collect_touched_index_codes(market_db, limit=5)
    second = pool.collect_touched_index_codes(market_db, limit=5)

    assert len(first) == 5
    assert first == second  # 排序后截断 ⇒ 可复现，不是「每次随机 5 个」
    assert pool.collect_touched_index_codes(market_db, limit=0) == []
