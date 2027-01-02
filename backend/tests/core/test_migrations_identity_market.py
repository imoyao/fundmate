# -*- coding: utf-8 -*-
"""身份表 market 收编迁移（交易所命名空间 → 契约市场）回归。"""

import pytest
from sqlalchemy import create_engine, text

from app.core.migrations_identity_market import migrate_identity_market_to_contract


def _engine(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "identity_market.db"}')
    with engine.begin() as conn:
        conn.execute(
            text(
                'CREATE TABLE watchlist_alerts ('
                'id INTEGER PRIMARY KEY, family_id INTEGER, symbol TEXT, market TEXT, venue TEXT, '
                'asset_type TEXT, alert_type TEXT)'
            )
        )
        conn.execute(
            text(
                'CREATE TABLE asset_metadata ('
                'id INTEGER PRIMARY KEY, family_id INTEGER, symbol TEXT, market TEXT, venue TEXT, asset_type TEXT)'
            )
        )
        conn.execute(
            text(
                'CREATE TABLE watchlist_event_subscriptions ('
                'id INTEGER PRIMARY KEY, family_id INTEGER, symbol TEXT, market TEXT, venue TEXT, '
                'asset_type TEXT, event_type TEXT)'
            )
        )
    return engine


def test_normalize_exchange_namespace_to_contract_market(tmp_path):
    engine = _engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO watchlist_alerts VALUES (1, 1, 'SZ159316', 'SZ', 'EXCHANGE', 'etf', 'DRAWDOWN')")
        )
        conn.execute(text("INSERT INTO asset_metadata VALUES (2, 1, 'SH600519', 'SH', 'EXCHANGE', 'stock')"))
        conn.execute(
            text(
                'INSERT INTO watchlist_event_subscriptions VALUES '
                "(3, 1, 'HK00700', 'HK', 'EXCHANGE', 'stock', 'MANAGER_CHANGE')"
            )
        )

    result = migrate_identity_market_to_contract(engine)
    assert result.startswith('[OK]'), result

    with engine.connect() as conn:
        assert conn.execute(text('SELECT market FROM watchlist_alerts WHERE id=1')).scalar() == 'CN_A'
        assert conn.execute(text('SELECT market FROM asset_metadata WHERE id=2')).scalar() == 'CN_A'
        assert conn.execute(text('SELECT market FROM watchlist_event_subscriptions WHERE id=3')).scalar() == 'CN_HK'

    again = migrate_identity_market_to_contract(engine)
    assert again.startswith('[SKIP]'), again


def test_collision_after_normalization_fails_closed(tmp_path):
    """归一后出现同业务键重复行必须显性失败并给修复 SQL，不得猜删。"""
    engine = _engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO watchlist_alerts VALUES (1, 1, 'SZ159316', 'SZ', 'EXCHANGE', 'etf', 'DRAWDOWN')")
        )
        conn.execute(
            text("INSERT INTO watchlist_alerts VALUES (2, 1, 'SZ159316', 'CN_A', 'EXCHANGE', 'etf', 'DRAWDOWN')")
        )

    with pytest.raises(RuntimeError, match='重复业务键'):
        migrate_identity_market_to_contract(engine)

    # 失败时不得留下一半改动
    with engine.connect() as conn:
        markets = {row[0] for row in conn.execute(text('SELECT market FROM watchlist_alerts')).fetchall()}
    assert markets == {'SZ', 'CN_A'}
