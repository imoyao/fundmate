# -*- coding: utf-8 -*-
"""目标配比组合作用域回归（2026-11-30）。

钉住四件事：

1. **加列**：`portfolio_id` 真的进了库，存量行取默认 0（= 家庭档），目标值一条不改；
2. **唯一键真的换了**：`(family_id, symbol)` → `(family_id, portfolio_id, symbol)`。
   旧键下「同一个标的在家庭档和组合档各定一个目标」会 IntegrityError，而这正是本次
   迁移的**唯一**存在理由——只加列不改键 = 组合目标永远存不进去；
3. **同档仍去重**：改键不能把「同一作用域同一标的不许两行」这条也弄丢；
4. **PG 分支**：发 `ADD COLUMN` + `DROP CONSTRAINT` + `CREATE UNIQUE INDEX`，
   不出现「非 SQLite 就跳过」（#2534 的两次生产停摆教训）。
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.migrations_strategy import migrate_target_allocation_portfolio_scope

from .migrations_pg_fake import PgFake

# 迁移前的真实形态：唯一键是表级 CONSTRAINT（SQLite 由 create_all 生成同名 autoindex）
_OLD_DDL = """
CREATE TABLE target_allocations (
    id INTEGER NOT NULL PRIMARY KEY,
    family_id INTEGER NOT NULL,
    symbol VARCHAR(30) NOT NULL,
    target_weight NUMERIC(5, 2) NOT NULL,
    notes VARCHAR(200),
    created_at DATETIME,
    updated_at DATETIME,
    CONSTRAINT uq_target_allocation_family_symbol UNIQUE (family_id, symbol)
);
CREATE INDEX ix_target_allocations_family_id ON target_allocations (family_id);
INSERT INTO target_allocations (family_id, symbol, target_weight, notes)
VALUES (1, '000300', 40.0, '核心仓'), (1, '110020', 30.0, NULL);
"""


@pytest.fixture
def old_db(tmp_path):
    path = tmp_path / 'old_user.db'
    conn = sqlite3.connect(str(path))
    conn.executescript(_OLD_DDL)
    conn.commit()
    conn.close()
    engine = create_engine(f'sqlite:///{path}')
    yield engine
    engine.dispose()


def _insert(engine, *, symbol, weight, portfolio_id=0, family_id=1) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO target_allocations'
                ' (family_id, portfolio_id, symbol, target_weight)'
                ' VALUES (:f, :p, :s, :w)'
            ),
            {'f': family_id, 'p': portfolio_id, 's': symbol, 'w': weight},
        )


def _table_ddl(engine) -> str:
    with engine.connect() as conn:
        return (
            conn.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name='target_allocations'")
            ).scalar()
            or ''
        )


def test_加列且存量行取默认家庭档(old_db):
    result = migrate_target_allocation_portfolio_scope(old_db)
    assert result.startswith('[OK]')

    cols = {c['name']: c for c in inspect(old_db).get_columns('target_allocations')}
    assert 'portfolio_id' in cols
    assert cols['portfolio_id']['nullable'] is False

    with old_db.connect() as conn:
        rows = list(
            conn.execute(text('SELECT symbol, portfolio_id, target_weight FROM target_allocations ORDER BY symbol'))
        )
    # 存量行的 portfolio_id 一律 0；目标值一个字都不动
    assert [(r[0], r[1], float(r[2])) for r in rows] == [('000300', 0, 40.0), ('110020', 0, 30.0)]


def test_同名标的可在家庭档与组合档共存(old_db):
    """旧唯一键 (family_id, symbol) 会在这里直接撞 —— 这条就是那个洞的回归网。"""
    migrate_target_allocation_portfolio_scope(old_db)

    _insert(old_db, symbol='000300', weight=60.0, portfolio_id=7)

    with old_db.connect() as conn:
        rows = dict(
            (r[0], float(r[1]))
            for r in conn.execute(
                text("SELECT portfolio_id, target_weight FROM target_allocations WHERE symbol='000300'")
            )
        )
    assert rows == {0: 40.0, 7: 60.0}


def test_同档同标的重插被唯一键拦下(old_db):
    """改键不能把去重弄丢：同一作用域同一标的仍然只许一行。"""
    migrate_target_allocation_portfolio_scope(old_db)

    with pytest.raises(Exception):
        _insert(old_db, symbol='000300', weight=55.0, portfolio_id=0)
    # 组合档同理
    _insert(old_db, symbol='000300', weight=60.0, portfolio_id=7)
    with pytest.raises(Exception):
        _insert(old_db, symbol='000300', weight=65.0, portfolio_id=7)


def test_family_id_索引在重建后仍存在(old_db):
    """SQLite 整表重建会把表上索引一起丢掉 —— 重建路径必须补回。"""
    migrate_target_allocation_portfolio_scope(old_db)
    names = {i['name'] for i in inspect(old_db).get_indexes('target_allocations')}
    assert 'ix_target_allocations_family_id' in names


def test_幂等_已迁移则不再发DDL(old_db):
    migrate_target_allocation_portfolio_scope(old_db)
    ddl_before = _table_ddl(old_db)
    second = migrate_target_allocation_portfolio_scope(old_db)
    assert second.startswith('[OK]')
    assert '无需改动' in second or '已是最新' in second
    assert _table_ddl(old_db) == ddl_before


def test_空库安全跳过(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "empty.db"}')
    try:
        assert migrate_target_allocation_portfolio_scope(engine).startswith('[SKIP]')
    finally:
        engine.dispose()


def test_PG分支发加列删旧键与唯一索引(monkeypatch):
    fake = PgFake({'target_allocations': ['id', 'family_id', 'symbol', 'target_weight', 'notes']})
    fake.install(monkeypatch)

    result = migrate_target_allocation_portfolio_scope(fake.engine)

    assert result.startswith('[OK]')
    joined = '\n'.join(fake.sql)
    assert 'ALTER TABLE target_allocations ADD COLUMN IF NOT EXISTS portfolio_id INTEGER NOT NULL DEFAULT 0' in joined
    assert 'DROP CONSTRAINT IF EXISTS uq_target_allocation_family_symbol' in joined
    assert (
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_target_allocation_family_portfolio_symbol '
        'ON target_allocations (family_id, portfolio_id, symbol)' in joined
    )
    # 幂等：第二次不应再发同样的 DDL
    fake.sql.clear()
    again = migrate_target_allocation_portfolio_scope(fake.engine)
    assert again.startswith('[OK]')
    assert not any('ADD COLUMN IF NOT EXISTS portfolio_id' in s for s in fake.sql)
    assert not any('CREATE UNIQUE INDEX' in s for s in fake.sql)
