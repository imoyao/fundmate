# -*- coding: utf-8 -*-
"""#3760 回归：`agent_session.messages` 存量行补稳定消息 id 的迁移.

钉四件事：

- 旧行（无 ``id``）执行后逐条补齐 id，已有的 id 不动（幂等、不换寻址）；
- 脏数据（不是 JSON / 不是数组 / 条目不是 dict）不抛错——迁移中断等于拒绝启动；
- 空库（表不存在）安全 skip，交给 create_all；
- PG 分支不早退（#2534）：绑值走 ``CAST(:raw AS json)``（json 列不能直接绑 str）。
"""

import json
import sqlite3

from sqlalchemy import create_engine, text

from app.core.migrations_agent_messages import migrate_agent_session_message_ids

from .migrations_pg_fake import PgFake


def _make_old_db(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute(
        """
        CREATE TABLE agent_session (
            id INTEGER PRIMARY KEY,
            session_id VARCHAR(36) NOT NULL UNIQUE,
            messages TEXT NOT NULL DEFAULT '[]'
        )
        """
    )
    rows = [
        (1, 's1', json.dumps([{'user': '总资产多少', 'assistant': 'ok'}])),
        (2, 's2', json.dumps([{'id': 'keep-me', 'user': '已有 id', 'assistant': 'a'}])),
        (3, 's3', 'not-a-json'),  # 脏数据
        (4, 's4', json.dumps([{'user': '第一轮', 'assistant': 'a'}, {'user': '第二轮', 'assistant': 'b'}])),
        (5, 's5', json.dumps({'not': 'a list'})),  # 形状不符
    ]
    conn.executemany('INSERT INTO agent_session(id, session_id, messages) VALUES (?, ?, ?)', rows)
    conn.commit()
    conn.close()


def _engine_for(path):
    return create_engine(f'sqlite:///{path.as_posix()}')


def test_backfills_missing_ids_and_keeps_existing(tmp_path):
    db = tmp_path / 'invest.db'
    _make_old_db(db)
    engine = _engine_for(db)

    result = migrate_agent_session_message_ids(engine)
    assert result.startswith('[OK]')

    with engine.connect() as conn:
        rows = dict(conn.execute(text('SELECT session_id, messages FROM agent_session')).fetchall())
    first = json.loads(rows['s1'])
    assert len(first[0]['id']) == 32
    assert first[0]['user'] == '总资产多少'
    assert json.loads(rows['s2'])[0]['id'] == 'keep-me'
    two = json.loads(rows['s4'])
    assert two[0]['id'] != two[1]['id']
    assert rows['s3'] == 'not-a-json'  # 脏行原样保留，不抛错
    assert json.loads(rows['s5']) == {'not': 'a list'}


def test_is_idempotent(tmp_path):
    db = tmp_path / 'invest.db'
    _make_old_db(db)
    engine = _engine_for(db)
    migrate_agent_session_message_ids(engine)
    with engine.connect() as conn:
        before = dict(conn.execute(text('SELECT session_id, messages FROM agent_session')).fetchall())
    assert migrate_agent_session_message_ids(engine).startswith('[SKIP]')
    with engine.connect() as conn:
        after = dict(conn.execute(text('SELECT session_id, messages FROM agent_session')).fetchall())
    assert before == after  # 第二次不动任何一行（不换 id）


def test_skips_when_table_missing(tmp_path):
    engine = _engine_for(tmp_path / 'empty.db')
    assert migrate_agent_session_message_ids(engine).startswith('[SKIP]')


def test_pg_branch_does_not_early_return_and_casts_json(monkeypatch):
    """PG 上 json 列不能直接绑 str（会报类型不匹配），故必须显式 CAST."""
    fake = PgFake(
        {'agent_session': ['id', 'session_id', 'messages']},
        rows=[(1, json.dumps([{'user': 'q', 'assistant': 'a'}]))],
    )
    fake.install(monkeypatch)

    result = migrate_agent_session_message_ids(fake.engine)

    assert result.startswith('[OK]'), f'PG 分支不许再返回跳过：{result}'
    sqls = [str(s) for s in fake.sql]
    assert any('CAST(:raw AS json)' in s for s in sqls), sqls


def test_pg_branch_missing_table_skips(monkeypatch):
    fake = PgFake({})
    fake.install(monkeypatch)
    assert migrate_agent_session_message_ids(fake.engine).startswith('[SKIP]')
