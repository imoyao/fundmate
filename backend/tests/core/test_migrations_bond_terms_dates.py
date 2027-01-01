# -*- coding: utf-8 -*-
"""M29/P2 convertible_bond_terms 转股期/强赎/摘牌日期列迁移。"""

import sqlite3

import pytest
from sqlalchemy import create_engine, inspect

from app.core.migrations_bond_terms import migrate_convertible_bond_terms_dates
from tests.core.migrations_pg_fake import PgFake

_COLUMNS = {'transfer_start_date', 'transfer_end_date', 'cease_date', 'redeem_notice_date', 'delist_date'}


def _make_old_db(path):
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE convertible_bond_terms (id INTEGER PRIMARY KEY, symbol VARCHAR(30));
        INSERT INTO convertible_bond_terms (id, symbol) VALUES (1, 'SH113672');
        """
    )
    conn.commit()
    conn.close()


def test_sqlite_old_db_gets_date_columns(tmp_path):
    db = tmp_path / 'old.db'
    _make_old_db(db)
    engine = create_engine(f'sqlite:///{db}')
    assert migrate_convertible_bond_terms_dates(engine).startswith('[OK]')
    cols = {c['name'] for c in inspect(engine).get_columns('convertible_bond_terms')}
    assert _COLUMNS <= cols
    assert migrate_convertible_bond_terms_dates(engine).startswith('[SKIP]')


def test_missing_table_skipped(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "empty.db"}')
    assert migrate_convertible_bond_terms_dates(engine).startswith('[SKIP]')


def test_pg_branch_adds_columns(monkeypatch):
    fake = PgFake({'convertible_bond_terms': ['id', 'symbol']})
    fake.install(monkeypatch)
    assert migrate_convertible_bond_terms_dates(fake.engine).startswith('[OK]')
    assert _COLUMNS <= set(fake.columns['convertible_bond_terms'])


def test_pg_silent_ddl_failure_raises(monkeypatch):
    fake = PgFake({'convertible_bond_terms': ['id', 'symbol']}, apply_ddl=False)
    fake.install(monkeypatch)
    with pytest.raises(RuntimeError, match='加列后仍缺列'):
        migrate_convertible_bond_terms_dates(fake.engine)
