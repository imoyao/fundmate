# -*- coding: utf-8 -*-
"""mcp_sync_tasks.started_at 补列迁移的回归网。

背景：#3320 把 worker CAS 认领列写进模型，却没给存量表补列，启动期
``_validate_schema`` 直接拒绝启动。判据：
- 老库（表在、列缺）执行后真的有列，存量行一字不改（NULL = 尚未认领）；
- 幂等：第二次返回 SKIP；空库安全跳过；
- PG 侧不早退，发出 ``ADD COLUMN IF NOT EXISTS`` 的合法 DDL；
- 真实 ``init_db`` 路径会挂这条迁移，老库不再被结构守卫挡住。
"""

import sqlite3

from sqlalchemy import create_engine, inspect, text

from app.core.migrations_mcp import migrate_mcp_sync_task_started_at

from .migrations_pg_fake import PgFake

_OLD_TABLE_SQL = """
CREATE TABLE mcp_sync_tasks (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    provider VARCHAR(50) NOT NULL,
    account_group VARCHAR(30) NOT NULL,
    upstream_account_id VARCHAR(100) NOT NULL,
    ledger_id INTEGER,
    force BOOLEAN DEFAULT 0,
    status VARCHAR(10) NOT NULL DEFAULT 'running',
    result_json TEXT,
    error_message VARCHAR(500),
    finished_at DATETIME,
    created_at DATETIME,
    updated_at DATETIME
);
"""

_SEED_SQL = (
    'INSERT INTO mcp_sync_tasks (id, user_id, provider, account_group, upstream_account_id, status) '
    "VALUES (1, 1, 'tzzb', 'fund_key', '80381665', 'running')"
)


def _old_db(path):
    conn = sqlite3.connect(str(path))
    conn.executescript(_OLD_TABLE_SQL)
    conn.execute(_SEED_SQL)
    conn.commit()
    conn.close()


def _engine_for(path):
    # Windows 上 as_posix() 才与 SQLAlchemy 的 sqlite URL 约定一致
    return create_engine(f'sqlite:///{path.as_posix()}')


def test_adds_column_to_old_table_without_rewriting_rows(tmp_path):
    db = tmp_path / 'invest.db'
    _old_db(db)

    result = migrate_mcp_sync_task_started_at(_engine_for(db))

    assert result.startswith('[OK]'), result
    engine = _engine_for(db)
    assert 'started_at' in {c['name'] for c in inspect(engine).get_columns('mcp_sync_tasks')}
    with engine.connect() as conn:
        rows = conn.execute(text('SELECT id, status, started_at FROM mcp_sync_tasks')).fetchall()
    assert len(rows) == 1
    assert tuple(rows[0]) == (1, 'running', None)  # 不回填：NULL 即未被认领


def test_idempotent_second_run_skips(tmp_path):
    db = tmp_path / 'invest.db'
    _old_db(db)
    engine = _engine_for(db)

    assert migrate_mcp_sync_task_started_at(engine).startswith('[OK]')
    assert migrate_mcp_sync_task_started_at(engine).startswith('[SKIP]')


def test_skip_when_table_absent(tmp_path):
    """空库由 create_all 按新模型建表，迁移不替它兜底。"""
    assert migrate_mcp_sync_task_started_at(_engine_for(tmp_path / 'empty.db')).startswith('[SKIP]')


def test_pg_branch_emits_add_column_if_not_exists(monkeypatch):
    """生产 user 域是 Postgres：不早退，DDL 必须是 PG 能吃的形态。"""
    fake = PgFake(
        {
            'mcp_sync_tasks': [
                'id',
                'user_id',
                'provider',
                'account_group',
                'upstream_account_id',
                'status',
                'finished_at',
            ]
        }
    )
    fake.install(monkeypatch)

    result = migrate_mcp_sync_task_started_at(fake.engine)

    assert result.startswith('[OK]'), result
    assert 'started_at' in fake.columns['mcp_sync_tasks']
    assert any('ALTER TABLE mcp_sync_tasks ADD COLUMN IF NOT EXISTS started_at TIMESTAMP' in sql for sql in fake.sql), (
        fake.sql
    )


def test_init_db_registers_migration_before_schema_guard(monkeypatch, tmp_path):
    """真实启动路径：老库缺列时 init_db 不再被 _validate_schema 拒绝。"""
    import app.core.database as database_mod
    from app.models.mcp_sync_task import McpSyncTask  # noqa: F401  # 注册 user 域表

    db = tmp_path / 'invest.db'
    _old_db(db)
    engine = _engine_for(db)
    # _engine_for 优先取模块属性（conftest 会把它们指向内存库），故直接改这两处
    monkeypatch.setattr(database_mod, 'engine', engine, raising=False)
    monkeypatch.setattr(database_mod, 'user_engine', engine, raising=False)

    database_mod.init_db()

    assert 'started_at' in {c['name'] for c in inspect(engine).get_columns('mcp_sync_tasks')}
