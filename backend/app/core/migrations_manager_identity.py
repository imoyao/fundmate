# -*- coding: utf-8 -*-
"""基金经理职业生涯身份层的表结构迁移（#4197）。

为什么单独成模块：``core/migrations.py`` 已冻结在基线行数上，新增迁移函数会顶破
``scripts/guard_service_size.py`` 的闸门；本文件只补 ``managers.person_id`` 这一列。
其余 5 张身份层表都是**新表**，由 ``create_all()`` 建出，不在此处。

为什么加列**不带 DEFAULT + 不回填**：``person_id`` 是「已由人工确认的同名归并」
的结果，存量行一律留 NULL —— 语义是「同名候选尚未确认，不得当成同一个人」，
**不得**在此自动回填或按姓名归并（#4197 硬约束）。

加列走 ``migrations._add_columns_if_missing`` 单一通道（SQLite / Postgres 都覆盖）。
"""

from loguru import logger

from app.core.migrations import _add_columns_if_missing, _table_exists

_COLUMNS = [('person_id', 'INTEGER')]


def migrate_manager_identity_columns(engine) -> str:
    """``managers`` 补 ``person_id`` 列（可空外键；存量行留 NULL，不自动合并）."""
    if not _table_exists(engine, 'managers'):
        return '[SKIP] managers 表不存在（空库，init_db 将按新模型建表）'
    added = _add_columns_if_missing(engine, 'managers', _COLUMNS)
    if added:
        logger.info(f'[OK] managers 增加身份列 person_id={added}（#4197）')
        return f'[OK] managers 增加 person_id={added}'
    return '[SKIP] managers.person_id 已存在'
