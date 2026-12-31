# -*- coding: utf-8 -*-
"""M29/P1 操作标注列迁移：SQLite 旧库补列 / 幂等 / 空库跳过 / PG 不早退。"""

import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.migrations_operations import migrate_transaction_operation_columns
from tests.core.migrations_pg_fake import PgFake

_COLUMNS = {
    'operation_code',
    'operation_origin',
    'operation_status',
    'operation_rule',
    'operation_evidence',
}


def _make_old_db(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY,
            symbol VARCHAR(30),
            amount INTEGER
        );
        INSERT INTO transactions (id, symbol, amount) VALUES (1, 'SH113672', 1896404);
        """
    )
    conn.commit()
    conn.close()


def test_sqlite_old_db_gets_columns_without_touching_rows(tmp_path):
    db = tmp_path / 'old.db'
    _make_old_db(db)
    engine = create_engine(f'sqlite:///{db}')

    result = migrate_transaction_operation_columns(engine)

    assert result.startswith('[OK]')
    cols = {c['name'] for c in inspect(engine).get_columns('transactions')}
    assert _COLUMNS <= cols
    with engine.connect() as conn:
        row = conn.execute(text('SELECT id, symbol, amount, operation_code FROM transactions')).one()
    assert tuple(row) == (1, 'SH113672', 1896404, None), '只加列不回填'


def test_idempotent(tmp_path):
    db = tmp_path / 'old.db'
    _make_old_db(db)
    engine = create_engine(f'sqlite:///{db}')
    assert migrate_transaction_operation_columns(engine).startswith('[OK]')
    assert migrate_transaction_operation_columns(engine).startswith('[SKIP]')


def test_missing_table_skipped(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "empty.db"}')
    assert migrate_transaction_operation_columns(engine).startswith('[SKIP]')


def test_pg_branch_adds_columns_with_if_not_exists(monkeypatch):
    fake = PgFake({'transactions': ['id', 'symbol']})
    fake.install(monkeypatch)
    result = migrate_transaction_operation_columns(fake.engine)
    assert result.startswith('[OK]')
    assert _COLUMNS <= set(fake.columns['transactions'])


def test_pg_ddl_silently_ignored_raises(monkeypatch):
    fake = PgFake({'transactions': ['id', 'symbol']}, apply_ddl=False)
    fake.install(monkeypatch)
    with pytest.raises(RuntimeError, match='加列后仍缺列'):
        migrate_transaction_operation_columns(fake.engine)
