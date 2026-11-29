# -*- coding: utf-8 -*-
"""mcp_sync_tasks 删除 ``force`` 列的迁移回归网。

为什么这条迁移必须有测试：它是「模型删列」在存量库上**唯一**的生效点。
``create_all()`` 只增表不改表，模型里删掉 ``force`` 之后，存量库那一列仍然是
``NOT NULL``，而 ORM 的 INSERT 不再带它 ⇒ 每次建对账任务都撞
``IntegrityError``、接口回 500。表结构在测试库里由 ``create_all`` 按新模型建，
**天生没有这一列**，所以既有任务测试全绿也发现不了——必须手工造「#3318 形态」
的老库才有网。

判据四条：
- 老库（``force BOOLEAN NOT NULL``）执行后列真的没了，且不带 force 的 INSERT 能成功
  （这是「点开始对账不 500」的直接判据）；
- 迁移前老库真的插不进不带 force 的行（证明这条网不是空转）；
- 幂等：第二次执行 ``[SKIP]``；
- 空库安全跳过；PG 侧发出的是合法形态（本地无 PG，用 ``PgFake`` 钉文本）。
"""

import sqlite3

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.migrations_mcp_sync_task import migrate_mcp_sync_task_drop_force

from .migrations_pg_fake import PgFake

#: #3318 建出来的真实形态：force 是 NOT NULL 且没有默认值
_TABLE_SQL = """
CREATE TABLE mcp_sync_tasks (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    provider VARCHAR(50) NOT NULL,
    account_group VARCHAR(30) NOT NULL,
    upstream_account_id VARCHAR(100) NOT NULL,
    ledger_id INTEGER,
    force BOOLEAN NOT NULL,
    status VARCHAR(10) NOT NULL DEFAULT 'running',
    result_json TEXT,
    error_message VARCHAR(500),
    started_at DATETIME,
    finished_at DATETIME,
    created_at DATETIME,
    updated_at DATETIME
);
"""

#: 与 ORM 建任务时的列清单一致（**不含 force**）——它就是会撞 NOT NULL 的那条语句
_INSERT = (
    'INSERT INTO mcp_sync_tasks '
    '(user_id, provider, account_group, upstream_account_id, ledger_id, status) '
    "VALUES (1, 'tzzb', 'fund_key', '80381665', 12, 'running')"
)


def _old_db(tmp_path):
    """造「存量库」：表在、force 是 NOT NULL。"""
    path = tmp_path / 'legacy.db'
    conn = sqlite3.connect(str(path))
    conn.executescript(_TABLE_SQL)
    conn.commit()
    conn.close()
    return create_engine(f'sqlite:///{path}')


def test_drops_column_and_unblocks_insert(tmp_path):
    engine = _old_db(tmp_path)

    # 迁移前：不带 force 的 INSERT 必须失败，否则这条用例证明不了任何事
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text(_INSERT))

    note = migrate_mcp_sync_task_drop_force(engine)
    assert note.startswith('[OK]'), note

    assert 'force' not in {c['name'] for c in inspect(engine).get_columns('mcp_sync_tasks')}

    with engine.begin() as conn:
        conn.execute(text(_INSERT))
        assert conn.execute(text('SELECT count(*) FROM mcp_sync_tasks')).scalar() == 1


def test_is_idempotent(tmp_path):
    engine = _old_db(tmp_path)
    migrate_mcp_sync_task_drop_force(engine)

    assert migrate_mcp_sync_task_drop_force(engine).startswith('[SKIP]')


def test_skips_when_table_missing(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "empty.db"}')

    assert migrate_mcp_sync_task_drop_force(engine).startswith('[SKIP]')


def test_postgres_path_emits_valid_ddl(monkeypatch):
    """本地没有 PG：用 PgFake 钉住「发的是 DROP COLUMN IF EXISTS」这个形态。

    为什么值得钉：PG 上 ``ALTER TABLE ... DROP COLUMN`` 不带 ``IF EXISTS`` 在列
    已不存在时会报错，而迁移要能重复执行（多进程同时启动、重启都会跑）。
    """
    fake = PgFake(
        {'mcp_sync_tasks': ['id', 'force']},
        not_null={'mcp_sync_tasks': ['force']},
    )
    fake.install(monkeypatch)

    note = migrate_mcp_sync_task_drop_force(fake.engine)

    assert note.startswith('[OK]'), note
    assert any('DROP COLUMN IF EXISTS force' in sql for sql in fake.sql), fake.sql
