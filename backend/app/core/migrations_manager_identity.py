# -*- coding: utf-8 -*-
"""基金经理职业生涯身份层的表结构迁移（#4197）。

为什么单独成模块：``core/migrations.py`` 已冻结在基线行数上，新增迁移函数会顶破
``scripts/guard_service_size.py`` 的闸门；本文件只补 ``managers`` 的两列：
``person_id``（人工确认的同名归并结果）与 ``em_manager_id``（天天基金官方经理 ID）。
其余 5 张身份层表都是**新表**，由 ``create_all()`` 建出，不在此处。

为什么加列**不带 DEFAULT + 不回填**：``person_id`` 存量留 NULL（同名候选未确认，不得按姓名归并）；
``em_manager_id`` 由 CLI ``backfill-em-id --apply`` 对齐回填（不联网的迁移不猜）。
加列走 ``migrations._add_columns_if_missing`` 单一通道（SQLite / Postgres 都覆盖）。
"""

from loguru import logger

from app.core.migrations import _add_columns_if_missing, _table_exists

_COLUMNS = [('person_id', 'INTEGER'), ('em_manager_id', 'VARCHAR(32)')]


def migrate_manager_identity_columns(engine) -> str:
    """``managers`` 补 ``person_id`` / ``em_manager_id`` 列（均可空，不自动回填）."""
    if not _table_exists(engine, 'managers'):
        return '[SKIP] managers 表不存在（空库，init_db 将按新模型建表）'
    added = _add_columns_if_missing(engine, 'managers', _COLUMNS)
    if added:
        logger.info(f'[OK] managers 增加身份列 {added}（#4197）')
        return f'[OK] managers 增加身份列 {added}'
    return '[SKIP] managers 身份列已存在'
