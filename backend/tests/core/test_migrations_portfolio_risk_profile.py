# -*- coding: utf-8 -*-
"""#1943 portfolios.risk_profile 补列迁移：SQLite 旧库补列 / 幂等 / 空库跳过 / PG 不早退。"""

import sqlite3

from sqlalchemy import create_engine, inspect

from app.core.migrations_portfolios import migrate_portfolio_risk_profile
from tests.core.migrations_pg_fake import PgFake

_COLUMN = 'risk_profile'


def _make_old_db(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE portfolios (
            id INTEGER PRIMARY KEY,
            name VARCHAR(100),
            family_id INTEGER
        );
        INSERT INTO portfolios (id, name, family_id) VALUES (1, '养老计划', 1);
        """
    )
    conn.commit()
    conn.close()


def _columns(engine) -> set:
    return {c['name'] for c in inspect(engine).get_columns('portfolios')}


def test_sqlite_old_db_gets_column_without_backfilling(tmp_path):
    db = tmp_path / 'old.db'
    _make_old_db(db)
    engine = create_engine(f'sqlite:///{db}')

    result = migrate_portfolio_risk_profile(engine)

    assert result.startswith('[OK]')
    assert _COLUMN in _columns(engine)
    with engine.connect().exec_driver_sql('SELECT risk_profile FROM portfolios') as conn:
        rows = conn.fetchall()
    # 存量行留 NULL：风险偏好是用户自述项，迁移不替用户选一档
    assert [r[0] for r in rows] == [None]


def test_idempotent(tmp_path):
    db = tmp_path / 'old.db'
    _make_old_db(db)
    engine = create_engine(f'sqlite:///{db}')
    migrate_portfolio_risk_profile(engine)
    second = migrate_portfolio_risk_profile(engine)
    assert second.startswith('[SKIP]')


def test_empty_db_is_skipped(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "empty.db"}')
    assert migrate_portfolio_risk_profile(engine).startswith('[SKIP]')


def test_pg_path_is_not_early_returned(monkeypatch):
    """PG 侧也必须真的发 DDL（不是「非 SQLite 就跳过」）。"""
    fake = PgFake({'portfolios': ['id', 'name', 'family_id']})
    fake.install(monkeypatch)
    result = migrate_portfolio_risk_profile(fake.engine)
    assert result.startswith('[OK]')
    assert any('ADD COLUMN IF NOT EXISTS risk_profile' in sql for sql in fake.sql)
