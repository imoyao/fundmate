# -*- coding: utf-8 -*-
"""mcp_sync_tasks 同账户 running 唯一索引迁移的回归网。

为什么这条迁移值得单独测：它是幂等的**唯一实际生效点**。``create_all()`` 只为缺失
的表建索引，而这张表在 #3318 就已经上线过——存量库不会因为模型里多了 ``Index``
就长出索引。迁移漏了不会报错，只会让去重静默退回「先查后插」，也就是这次要修的
那个竞态原样复现，且没人会发现。

判据五条：
- 老库（表在、索引不在）执行后真的建出**唯一**索引；
- 索引是**部分**索引：只约束 running，同账户的多条终态行（历史任务）必须允许——
  否则表里每账户只能留一行，任务历史全丢；
- 建索引前先合并重复 running 行（唯一索引在重复数据上创建会直接失败，卡住启动）；
- 幂等：第二次执行 ``[SKIP]``、不发 DDL；
- 空库安全跳过；PG 侧发出的是合法形态（本地无 PG，用 ``PgFake`` 钉文本）。
"""

import sqlite3

import pytest
from sqlalchemy import create_engine, inspect

from app.core.migrations_mcp import (
    MERGED_RUNNING_MESSAGE,
    RUNNING_INDEX,
    migrate_mcp_sync_task_running_index,
)

from .migrations_pg_fake import PgFake

_TABLE_SQL = """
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
    started_at DATETIME,
    finished_at DATETIME,
    created_at DATETIME,
    updated_at DATETIME
);
"""


def _old_db(path, rows=()) -> sqlite3.Connection:
    """造「#3318 形态」的库：表在，索引不在。"""
    conn = sqlite3.connect(str(path))
    conn.executescript(_TABLE_SQL)
    conn.executemany(
        'INSERT INTO mcp_sync_tasks(id, user_id, provider, account_group, upstream_account_id, status) '
        'VALUES (?, 1, ?, ?, ?, ?)',
        rows,
    )
    conn.commit()
    return conn


def _engine_for(path):
    # Windows 上 as_posix() 才与 SQLAlchemy 的 sqlite URL 约定一致
    return create_engine(f'sqlite:///{path.as_posix()}')


def test_builds_partial_unique_index_on_existing_table(tmp_path):
    """表已存在、索引缺失（存量库的真实形态）⇒ 迁移必须补上，且约束真的生效。"""
    db = tmp_path / 'invest.db'
    _old_db(db).close()
    engine = _engine_for(db)

    assert migrate_mcp_sync_task_running_index(engine).startswith('[OK]')

    indexes = {item['name']: item for item in inspect(engine).get_indexes('mcp_sync_tasks')}
    assert RUNNING_INDEX in indexes
    assert bool(indexes[RUNNING_INDEX]['unique']) is True

    conn = sqlite3.connect(str(db))
    try:
        conn.execute(
            'INSERT INTO mcp_sync_tasks(id, user_id, provider, account_group, upstream_account_id, status) '
            "VALUES (101, 1, 'tzzb', 'fund_key', '80381665', 'running')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                'INSERT INTO mcp_sync_tasks(id, user_id, provider, account_group, upstream_account_id, status) '
                "VALUES (102, 1, 'tzzb', 'fund_key', '80381665', 'running')"
            )
    finally:
        conn.close()


def test_partial_index_allows_many_terminal_rows(tmp_path):
    """只约束 running：同一账户可以有任意多条 success/error（历史任务必须留得住）。

    如果索引不是部分的（漏了 WHERE），这里第二次插入就会炸——那张表就变成
    「每账户一条」，同步历史与审计对不上，排查时无从下手。
    """
    db = tmp_path / 'invest.db'
    _old_db(db).close()
    engine = _engine_for(db)
    migrate_mcp_sync_task_running_index(engine)
    # 先钉住索引**确实存在**：否则「三行都插进去了」可能只是因为压根没有索引，
    # 这条用例就变成了空转
    assert RUNNING_INDEX in {item['name'] for item in inspect(engine).get_indexes('mcp_sync_tasks')}

    conn = sqlite3.connect(str(db))
    try:
        conn.execute(
            'INSERT INTO mcp_sync_tasks(id, user_id, provider, account_group, upstream_account_id, status) '
            "VALUES (201, 1, 'tzzb', 'fund_key', '80381665', 'error')"
        )
        conn.execute(
            'INSERT INTO mcp_sync_tasks(id, user_id, provider, account_group, upstream_account_id, status) '
            "VALUES (202, 1, 'tzzb', 'fund_key', '80381665', 'success')"
        )
        conn.execute(
            'INSERT INTO mcp_sync_tasks(id, user_id, provider, account_group, upstream_account_id, status) '
            "VALUES (203, 1, 'tzzb', 'fund_key', '80381665', 'running')"
        )
    finally:
        conn.close()


def test_collapses_duplicate_running_before_indexing(tmp_path):
    """存量里已有同账户两条 running（旧实现并发时留下的）⇒ 先合并，再建索引。

    不合并的话唯一索引创建会失败、迁移抛错、启动卡住——而这些重复行恰恰是这次
    修复要清理的存量。保留最新一条（它最可能是真的还在跑的那个）。
    """
    db = tmp_path / 'invest.db'
    _old_db(
        db,
        [
            (1, 'tzzb', 'fund_key', '80381665', 'running'),
            (2, 'tzzb', 'fund_key', '80381665', 'running'),
        ],
    ).close()
    engine = _engine_for(db)

    result = migrate_mcp_sync_task_running_index(engine)

    assert result.startswith('[OK]')
    assert '1' in result  # 合并条数进了返回值，便于运维核对
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute('SELECT id, status, error_message FROM mcp_sync_tasks ORDER BY id').fetchall()
    finally:
        conn.close()
    assert rows[0][1] == 'error'
    assert rows[0][2] == MERGED_RUNNING_MESSAGE
    assert rows[1] == (2, 'running', None)


def test_idempotent_second_run_skips(tmp_path):
    """第二次执行不发 DDL、返回 SKIP（每次启动都会跑它）。"""
    db = tmp_path / 'invest.db'
    _old_db(db).close()
    engine = _engine_for(db)

    assert migrate_mcp_sync_task_running_index(engine).startswith('[OK]')
    assert migrate_mcp_sync_task_running_index(engine).startswith('[SKIP]')


def test_skip_when_table_absent(tmp_path):
    """空库（还没建表）安全跳过——init_db 会按新模型建表，索引随之建好。"""
    engine = _engine_for(tmp_path / 'empty.db')

    assert migrate_mcp_sync_task_running_index(engine).startswith('[SKIP]')


def test_index_name_matches_model_definition():
    """迁移里的索引名必须与模型 ``Index`` 同名：两条建索引路径（新库 create_all /
    老库迁移）名字不同就会留下两条等价索引，后面谁也说不清哪条在生效。"""
    from app.models.mcp_sync_task import McpSyncTask

    assert RUNNING_INDEX in {item.name for item in McpSyncTask.__table__.indexes}


def test_pg_branch_emits_partial_index_ddl(monkeypatch):
    """PG（生产 user 域）不早退，且 DDL 是 PG 能吃的形态——部分索引的 WHERE 必须带上。"""
    fake = PgFake(
        {
            'mcp_sync_tasks': [
                'id',
                'user_id',
                'provider',
                'account_group',
                'upstream_account_id',
                'status',
                'error_message',
                'finished_at',
            ]
        }
    )
    fake.install(monkeypatch)

    result = migrate_mcp_sync_task_running_index(fake.engine)

    assert result.startswith('[OK]'), result
    assert RUNNING_INDEX in fake.unique_indexes.get('mcp_sync_tasks', [])
    assert any("WHERE status = 'running'" in sql for sql in fake.sql), fake.sql
