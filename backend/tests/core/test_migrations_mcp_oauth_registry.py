# -*- coding: utf-8 -*-
"""mcp_oauth_clients.registered_redirect_uris 补列迁移回归。

存量行留 NULL（集合未知 ⇒ 服务层重新 DCR），不猜、不回填；幂等；空库跳过。
"""

import sqlite3

from sqlalchemy import create_engine, inspect, text

from app.core.migrations_mcp_oauth_registry import migrate_mcp_oauth_client_redirect_uris

_OLD_TABLE_SQL = """
CREATE TABLE mcp_oauth_clients (
    id INTEGER PRIMARY KEY,
    provider VARCHAR(50) NOT NULL UNIQUE,
    client_id VARCHAR(255) NOT NULL,
    registered_at DATETIME NOT NULL,
    created_at DATETIME,
    updated_at DATETIME
);
"""
_SEED_SQL = "INSERT INTO mcp_oauth_clients (provider, client_id, registered_at) VALUES ('qieman', 'old-cid', '2026-11-28 20:12:37')"


def _engine(path):
    return create_engine(f'sqlite:///{path.as_posix()}')


def _old_db(path):
    conn = sqlite3.connect(str(path))
    conn.executescript(_OLD_TABLE_SQL)
    conn.execute(_SEED_SQL)
    conn.commit()
    conn.close()


def test_adds_column_without_rewriting_rows(tmp_path):
    db = tmp_path / 'invest.db'
    _old_db(db)
    engine = _engine(db)

    assert migrate_mcp_oauth_client_redirect_uris(engine).startswith('[OK]')
    assert 'registered_redirect_uris' in {c['name'] for c in inspect(engine).get_columns('mcp_oauth_clients')}
    with engine.connect() as conn:
        rows = conn.execute(
            text('SELECT provider, client_id, registered_redirect_uris FROM mcp_oauth_clients')
        ).fetchall()
    assert tuple(rows[0]) == ('qieman', 'old-cid', None)


def test_idempotent_and_skip_empty_db(tmp_path):
    db = tmp_path / 'invest.db'
    _old_db(db)
    engine = _engine(db)
    assert migrate_mcp_oauth_client_redirect_uris(engine).startswith('[OK]')
    assert migrate_mcp_oauth_client_redirect_uris(engine).startswith('[SKIP]')
    assert migrate_mcp_oauth_client_redirect_uris(_engine(tmp_path / 'empty.db')).startswith('[SKIP]')
