# -*- coding: utf-8 -*-
"""target_allocations 表结构迁移：目标配比支持组合作用域（2026-11-30）。

为什么单独成模块
----------------
``core/migrations.py`` 已 3014 行、被 ``scripts/guard_service_size.py`` 冻结在基线
（只减不增），新增迁移函数必然顶破行数闸门。与 ``migrations_agent.py`` /
``migrations_ledgers.py`` 同一处置：本文件只服务 ``target_allocations`` 一张表，
主文件不 import 它——由 ``core/database.py`` 直接 import 并调用（同 ``migrations_ledgers``）。

为什么加列而不是建新表
--------------------
``create_all()`` 只建表不补列，``_validate_schema`` 见「模型有列、库里没有」会直接
拒绝启动，故存量库必须由这里补 ``portfolio_id``。加列走 ``migrations._add_columns_if_missing``，
不重写方言分支。

为什么 ``portfolio_id`` 用 0 而不是 NULL
--------------------------------------
SQLite 与 PG 的唯一约束都把 NULL 视为互不相等：用 NULL 表示「家庭默认」会让那一档
可以被重复插入，唯一键形同虚设。故用哨兵 ``0``（``FAMILY_DEFAULT_PORTFOLIO_ID``），
且**不建外键**——``0`` 不是 ``portfolios`` 表的行。
"""

import re

from loguru import logger
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.core.migrations import (
    _add_columns_if_missing,
    _ensure_index,
    _is_postgres,
    _table_exists,
)

# ── target_allocations 组合作用域（2026-11-30）─────────────────────────────────
#
# 目标配比原先只有家庭级一套（唯一键 `(family_id, symbol)`）。组合是**问责单元**：
# 养老 / 教育 / 日常三笔钱的风险预算不同，共用一份「投资政策声明」在语义上就错了。
#
# 本次把唯一键扩为 `(family_id, portfolio_id, symbol)`，`portfolio_id = 0` 表示家庭
# 默认档（为什么不用 NULL 见 `domains/strategy/models.py` 的模块常量说明）。
#
# 方言：SQLite 不支持改表级 UNIQUE，走「建新表→拷贝→删旧→改名」（与本文件既有
# watchlist 系列同一套路）；PG 支持 `DROP CONSTRAINT` + `CREATE UNIQUE INDEX`。
# 两条路径的终态唯一键**同名**，便于按名判定幂等。

_TARGET_ALLOCATION_TABLE = 'target_allocations'
_TARGET_ALLOCATION_OLD_UK = 'uq_target_allocation_family_symbol'
_TARGET_ALLOCATION_NEW_UK = 'uq_target_allocation_family_portfolio_symbol'
_TARGET_ALLOCATION_FAMILY_INDEX = 'ix_target_allocations_family_id'


def _sqlite_rebuild_target_allocations(engine: Engine) -> bool:
    """SQLite 侧把唯一键换成三列形态；返回 True = 本次真的重建过。

    幂等判据是 DDL 里是否已含新约束名——已含则一行 DDL 都不发。
    `family_id` 的普通索引由 DROP TABLE 一并带走，调用方负责补回。
    """
    with engine.connect() as conn:
        ddl = conn.execute(
            text(f"SELECT sql FROM sqlite_master WHERE type='table' AND name='{_TARGET_ALLOCATION_TABLE}'")
        ).scalar()
    if ddl is None or _TARGET_ALLOCATION_NEW_UK in ddl:
        return False

    triple = f'CONSTRAINT {_TARGET_ALLOCATION_NEW_UK} UNIQUE (family_id, portfolio_id, symbol)'
    new_ddl = re.sub(
        rf'CONSTRAINT\s+{_TARGET_ALLOCATION_OLD_UK}\s+UNIQUE\s*\([^)]*\)',
        triple,
        ddl,
        count=1,
    )
    if new_ddl == ddl:
        # 无名约束兜底：旧库可能是 `UNIQUE (family_id, symbol)` 的裸形态
        new_ddl = re.sub(
            r'UNIQUE\s*\(\s*family_id\s*,\s*symbol\s*\)',
            triple,
            ddl,
            count=1,
        )
    if new_ddl == ddl:
        raise RuntimeError(f'未找到 target_allocations 的旧唯一键，表结构异常，请人工确认：\n{ddl}')

    cols = [c['name'] for c in inspect(engine).get_columns(_TARGET_ALLOCATION_TABLE)]
    col_list = ', '.join(cols)
    staging = f'{_TARGET_ALLOCATION_TABLE}_new'
    new_ddl = new_ddl.replace(f'CREATE TABLE {_TARGET_ALLOCATION_TABLE}', f'CREATE TABLE {staging}', 1)

    with engine.connect() as conn:
        conn.execute(text('PRAGMA foreign_keys=OFF'))
        conn.execute(text(f'DROP TABLE IF EXISTS {staging}'))
        conn.execute(text(new_ddl))
        conn.execute(text(f'INSERT INTO {staging} ({col_list}) SELECT {col_list} FROM {_TARGET_ALLOCATION_TABLE}'))
        conn.execute(text(f'DROP TABLE {_TARGET_ALLOCATION_TABLE}'))
        conn.execute(text(f'ALTER TABLE {staging} RENAME TO {_TARGET_ALLOCATION_TABLE}'))
        conn.commit()
    return True


def migrate_target_allocation_portfolio_scope(engine: Engine) -> str:
    """目标配比支持组合作用域：加 `portfolio_id` + 唯一键改三列（幂等）。

    只加列与改约束，**不回填、不改任何目标值**：存量行的 `portfolio_id` 取默认 0
    （= 家庭档），语义恰好等于迁移前的「一套家庭目标」，故用户看到的结果不变。
    """
    if not _table_exists(engine, _TARGET_ALLOCATION_TABLE):
        return '[SKIP] target_allocations 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, _TARGET_ALLOCATION_TABLE, [('portfolio_id', 'INTEGER NOT NULL DEFAULT 0')])

    if _is_postgres(engine):
        with engine.connect() as conn:
            conn.execute(
                text(f'ALTER TABLE {_TARGET_ALLOCATION_TABLE} DROP CONSTRAINT IF EXISTS {_TARGET_ALLOCATION_OLD_UK}')
            )
            conn.commit()
        # family_id 索引在 PG 路径上不会被删，`IF NOT EXISTS` 保证幂等
        _ensure_index(
            engine,
            _TARGET_ALLOCATION_FAMILY_INDEX,
            f'CREATE INDEX IF NOT EXISTS {_TARGET_ALLOCATION_FAMILY_INDEX} ON {_TARGET_ALLOCATION_TABLE} (family_id)',
            table=_TARGET_ALLOCATION_TABLE,
        )
        created = _ensure_index(
            engine,
            _TARGET_ALLOCATION_NEW_UK,
            f'CREATE UNIQUE INDEX IF NOT EXISTS {_TARGET_ALLOCATION_NEW_UK} '
            f'ON {_TARGET_ALLOCATION_TABLE} (family_id, portfolio_id, symbol)',
            table=_TARGET_ALLOCATION_TABLE,
        )
        head = '已建' if created else '已存在'
        tail = f'，补列 {added}' if added else ''
        if created or added:
            logger.info(f'[OK] target_allocations 组合作用域（PG）：唯一键{head}{tail}')
        return f'[OK] target_allocations 唯一键（family/portfolio/symbol）{head}{tail}'

    rebuilt = _sqlite_rebuild_target_allocations(engine)
    # 重建会连表上索引一起丢掉：无论是否本次重建，都按名补一次（幂等）
    _ensure_index(
        engine,
        _TARGET_ALLOCATION_FAMILY_INDEX,
        f'CREATE INDEX IF NOT EXISTS {_TARGET_ALLOCATION_FAMILY_INDEX} ON {_TARGET_ALLOCATION_TABLE} (family_id)',
        table=_TARGET_ALLOCATION_TABLE,
    )
    with engine.connect() as conn:
        ddl2 = conn.execute(
            text(f"SELECT sql FROM sqlite_master WHERE type='table' AND name='{_TARGET_ALLOCATION_TABLE}'")
        ).scalar()
    if _TARGET_ALLOCATION_NEW_UK not in (ddl2 or ''):
        raise RuntimeError('target_allocations 唯一键迁移后校验失败')
    parts = []
    if rebuilt:
        parts.append('已重建唯一键为 (family_id, portfolio_id, symbol)')
    if added:
        parts.append(f'补列 portfolio_id={added}')
    summary = '；'.join(parts)
    if summary:
        logger.info(f'[OK] target_allocations 组合作用域：{summary}')
    return f'[OK] {summary if summary else "已是最新（无需改动）"}'
