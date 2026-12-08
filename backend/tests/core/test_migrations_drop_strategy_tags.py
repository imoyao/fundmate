# -*- coding: utf-8 -*-
"""持仓标签两张表的下线迁移（2026-12-01）。

钉住三件事：

1. **真删**：迁移后 `strategy_tags` / `position_strategy_tags` 都不在 `sqlite_master`
   里（不是改名、也不是清空）；
2. **顺序**：子表先删——SQLite 开着 `foreign_keys` 时，父表若有残留子行会直接报错，
   所以迁移必须是「先 position_strategy_tags 后 strategy_tags」；
3. **幂等**：第二次跑返回 `[SKIP]`，空库（`create_all` 已按新模型建表）同样 `[SKIP]`
   —— 不能因为「表不存在」而抛错，否则老库/新库总有一侧起不来。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event, inspect, text

from app.core.migrations_strategy_cleanup import migrate_drop_strategy_tag_tables

# 迁移前的真实形态（`create_all` 按旧模型生成）：父表 + 子表（两条 FK + 联合唯一约束）。
# `positions` 只建最小壳：`position_strategy_tags.position_id` 的 FK 指向它，缺表插入会报
# `no such table`（与真实库同形态，不能省）。
_OLD_DDL = """
CREATE TABLE positions (id INTEGER NOT NULL PRIMARY KEY);
CREATE TABLE strategy_tags (
    id INTEGER NOT NULL PRIMARY KEY,
    family_id INTEGER NOT NULL,
    name VARCHAR(50) NOT NULL UNIQUE,
    created_at DATETIME,
    updated_at DATETIME
);
CREATE TABLE position_strategy_tags (
    id INTEGER NOT NULL PRIMARY KEY,
    family_id INTEGER NOT NULL,
    position_id INTEGER NOT NULL,
    strategy_tag_id INTEGER NOT NULL,
    CONSTRAINT uq_position_strategy_tag UNIQUE (position_id, strategy_tag_id),
    FOREIGN KEY(position_id) REFERENCES positions (id) ON DELETE CASCADE,
    FOREIGN KEY(strategy_tag_id) REFERENCES strategy_tags (id) ON DELETE CASCADE
);
INSERT INTO positions (id) VALUES (20);
INSERT INTO strategy_tags (family_id, name) VALUES (1, '成长'), (1, '固收');
INSERT INTO position_strategy_tags (family_id, position_id, strategy_tag_id) VALUES (1, 20, 1);
"""


@pytest.fixture
def old_db(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "old.db"}')

    # 真实运行库里 `PRAGMA foreign_keys=ON`（db_factory 建连接时开），夹具同口径。
    # 注意：这条 **不能** 用来测「先删父表会报错」——SQLite 实测不校验（`foreign_keys=ON`
    # 下 DROP 父表照样成功），顺序判据在 `test_删除顺序_子表在前` 里白盒钉住。
    @event.listens_for(engine, 'connect')
    def _fk_on(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.execute('PRAGMA foreign_keys=ON')

    with engine.begin() as conn:
        for stmt in filter(None, (s.strip() for s in _OLD_DDL.split(';'))):
            conn.execute(text(stmt))
    yield engine
    engine.dispose()


def _tables(engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def test_迁移后两张表都不存在(old_db):
    assert {'strategy_tags', 'position_strategy_tags'} <= _tables(old_db)

    result = migrate_drop_strategy_tag_tables(old_db)

    assert result.startswith('[OK]')
    remaining = _tables(old_db)
    assert 'strategy_tags' not in remaining
    assert 'position_strategy_tags' not in remaining


def test_重复执行返回SKIP_不抛错(old_db):
    assert migrate_drop_strategy_tag_tables(old_db).startswith('[OK]')
    assert migrate_drop_strategy_tag_tables(old_db) == '[SKIP] 持仓标签表已不存在'


def test_空库直接SKIP(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "empty.db"}')
    try:
        assert migrate_drop_strategy_tag_tables(engine) == '[SKIP] 持仓标签表已不存在'
    finally:
        engine.dispose()


def test_只删标签表_不碰其它表(old_db):
    """守卫面：迁移的 DROP 名单必须是白名单，不能顺手带走同域其它表。"""
    with old_db.begin() as conn:
        conn.execute(
            text('CREATE TABLE target_allocations (id INTEGER PRIMARY KEY, family_id INTEGER, symbol VARCHAR(30))')
        )

    migrate_drop_strategy_tag_tables(old_db)

    assert 'target_allocations' in _tables(old_db)


def test_删除顺序_子表在前(monkeypatch):
    """PG 侧先删父表会被外键依赖拒绝；SQLite 不校验，只能断言 DDL 序列。

    这是本文件里唯一能锁住顺序的判据：把 `_DROPPED_TAG_TABLES` 反过来必须让它红，
    且不依赖任何引擎的报错行为（SQLite 实测不报，见 migrations_strategy 注释）。
    """
    from app.core import migrations_strategy_cleanup as ms

    issued: list[str] = []

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def execute(self, stmt):
            issued.append(str(stmt))

    class _FakeEngine:
        def begin(self):
            return _FakeConn()

    monkeypatch.setattr(ms, '_table_exists', lambda engine, table: True)

    ms.migrate_drop_strategy_tag_tables(_FakeEngine())

    assert issued == [
        'DROP TABLE IF EXISTS position_strategy_tags',
        'DROP TABLE IF EXISTS strategy_tags',
    ]
