# -*- coding: utf-8 -*-
"""账本同步（D140 / D141）两步结构迁移的回归网：补列 + 清理被推翻的旁路表。

为什么这条迁移必须单独钉住：``create_all()`` **不给存量表加列**（#2534），
而 ``_validate_schema`` 会因「模型有列、库没列」拒绝启动——线上的库全都有
``mcp_sync_audits`` 表（#3304 起），漏了这条迁移就是**升级即停摆**。

判据：
- 老库（表在、两列缺）执行后真有列，存量行一字不改（NULL = 该行早于本列）；
- 幂等：第二次返回 SKIP；空库安全跳过（create_all 按新模型建表）；
- PG 侧不早退，发出 ``ADD COLUMN IF NOT EXISTS`` 的合法 DDL；
- 真实 ``init_db`` 路径挂上了这条迁移，老库不再被结构守卫挡住。
"""

import sqlite3

from sqlalchemy import create_engine, inspect, text

from app.core.migrations_mcp_ledger_sync import (
    migrate_mcp_account_snapshots_cleanup,
    migrate_mcp_sync_audit_statement,
)

from .migrations_pg_fake import PgFake

#: #3315 阶段的形态：已有 ledger_id，但没有 D140 的两列
_OLD_TABLE_SQL = """
CREATE TABLE mcp_sync_audits (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    provider VARCHAR(50) NOT NULL,
    tool VARCHAR(100) NOT NULL,
    accounts_json TEXT NOT NULL DEFAULT '[]',
    confidence VARCHAR(10) NOT NULL,
    reasons_json TEXT NOT NULL DEFAULT '[]',
    forced BOOLEAN NOT NULL DEFAULT 0,
    imported BOOLEAN NOT NULL DEFAULT 0,
    ledger_id INTEGER,
    payload TEXT,
    created_at DATETIME,
    updated_at DATETIME
);
"""

_SEED_SQL = (
    'INSERT INTO mcp_sync_audits (id, user_id, provider, tool, confidence, ledger_id, payload) '
    "VALUES (1, 1, 'tzzb', 'queryStockPosition', 'high', 12, '{\"totalAsset\": \"21481.00\"}')"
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


def test_adds_columns_to_old_table_without_rewriting_rows(tmp_path):
    db = tmp_path / 'invest.db'
    _old_db(db)

    result = migrate_mcp_sync_audit_statement(_engine_for(db))

    assert result.startswith('[OK]'), result
    engine = _engine_for(db)
    columns = {c['name'] for c in inspect(engine).get_columns('mcp_sync_audits')}
    assert {'upstream_account_id', 'summary_json'} <= columns
    with engine.connect() as conn:
        row = conn.execute(text('SELECT id, ledger_id, payload FROM mcp_sync_audits')).fetchone()
    # 不回填：NULL 的正确语义是「这一行早于本列」，读侧跳过而不是替它猜一个账户
    assert tuple(row) == (1, 12, '{"totalAsset": "21481.00"}')


def test_idempotent_second_run_skips(tmp_path):
    db = tmp_path / 'invest.db'
    _old_db(db)
    engine = _engine_for(db)

    assert migrate_mcp_sync_audit_statement(engine).startswith('[OK]')
    assert migrate_mcp_sync_audit_statement(engine).startswith('[SKIP]')


def test_skip_when_table_absent(tmp_path):
    """空库由 create_all 按新模型建表，迁移不替它兜底。"""
    assert migrate_mcp_sync_audit_statement(_engine_for(tmp_path / 'empty.db')).startswith('[SKIP]')


def test_pg_branch_emits_add_column_if_not_exists(monkeypatch):
    """生产 user 域是 Postgres：不早退，DDL 必须是 PG 能吃的形态。"""
    fake = PgFake(
        {
            'mcp_sync_audits': [
                'id',
                'user_id',
                'provider',
                'tool',
                'accounts_json',
                'confidence',
                'reasons_json',
                'forced',
                'imported',
                'ledger_id',
                'payload',
            ]
        }
    )
    fake.install(monkeypatch)

    result = migrate_mcp_sync_audit_statement(fake.engine)

    assert result.startswith('[OK]'), result
    assert {'upstream_account_id', 'summary_json'} <= set(fake.columns['mcp_sync_audits'])
    assert any(
        'ALTER TABLE mcp_sync_audits ADD COLUMN IF NOT EXISTS upstream_account_id VARCHAR(100)' in sql
        for sql in fake.sql
    ), fake.sql
    assert any('ALTER TABLE mcp_sync_audits ADD COLUMN IF NOT EXISTS summary_json TEXT' in sql for sql in fake.sql), (
        fake.sql
    )


def test_init_db_registers_migration_before_schema_guard(monkeypatch, tmp_path):
    """真实启动路径：老库缺列时 init_db 不再被 _validate_schema 拒绝。"""
    import app.core.database as database_mod
    from app.models.mcp_sync_audit import McpSyncAudit  # noqa: F401  # 注册 user 域表

    db = tmp_path / 'invest.db'
    _old_db(db)
    engine = _engine_for(db)
    # _engine_for 优先取模块属性（conftest 会把它们指向内存库），故直接改这两处
    monkeypatch.setattr(database_mod, 'engine', engine, raising=False)
    monkeypatch.setattr(database_mod, 'user_engine', engine, raising=False)

    database_mod.init_db()

    columns = {c['name'] for c in inspect(engine).get_columns('mcp_sync_audits')}
    assert {'upstream_account_id', 'summary_json'} <= columns


# ── 清理 D140 初版建的旁路表（D141）──
_SNAPSHOT_TABLE_SQL = """
CREATE TABLE mcp_account_snapshots (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    provider VARCHAR(50) NOT NULL,
    account_group VARCHAR(30) NOT NULL,
    upstream_account_id VARCHAR(100) NOT NULL,
    ledger_id INTEGER,
    snapshot_date DATE NOT NULL,
    total_asset_cents INTEGER
);
"""


def _with_snapshot_table(path, rows=0):
    conn = sqlite3.connect(str(path))
    conn.executescript(_SNAPSHOT_TABLE_SQL)
    for index in range(rows):
        conn.execute(
            'INSERT INTO mcp_account_snapshots '
            '(user_id, provider, account_group, upstream_account_id, ledger_id, snapshot_date, total_asset_cents) '
            "VALUES (1, 'tzzb', 'fund_key', '80381665', 12, '2026-11-30', 2148100)"
        )
    conn.commit()
    conn.close()


def test_cleanup_drops_empty_rejected_table(tmp_path):
    """空表就删：写入点已移除，留着等于给后来者留一个选错口径的机会。"""
    db = tmp_path / 'invest.db'
    _with_snapshot_table(db, rows=0)

    result = migrate_mcp_account_snapshots_cleanup(_engine_for(db))

    assert result.startswith('[OK]'), result
    assert 'mcp_account_snapshots' not in inspect(_engine_for(db)).get_table_names()


def test_cleanup_keeps_table_when_it_has_rows(tmp_path):
    """非空不删：那些声明在审计行里没有副本，静默销毁唯一证据比「迁移成功」更糟。"""
    db = tmp_path / 'invest.db'
    _with_snapshot_table(db, rows=2)

    result = migrate_mcp_account_snapshots_cleanup(_engine_for(db))

    assert result.startswith('[WARN]'), result
    assert 'mcp_account_snapshots' in inspect(_engine_for(db)).get_table_names()
    with _engine_for(db).connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM mcp_account_snapshots')).scalar() == 2


def test_cleanup_skips_when_table_absent(tmp_path):
    """从未升级过初版的库：什么也不做（不是失败）。"""
    assert migrate_mcp_account_snapshots_cleanup(_engine_for(tmp_path / 'fresh.db')).startswith('[SKIP]')
