# -*- coding: utf-8 -*-
"""M29/P1：transactions 操作标注列迁移（独立模块，避免继续堆厚 migrations.py）。"""

from loguru import logger
from sqlalchemy.engine import Engine

from app.core.migrations import _add_columns_if_missing, _table_exists

_OPERATION_COLUMNS = [
    ('operation_code', 'VARCHAR(32)'),
    ('operation_origin', 'VARCHAR(16)'),
    ('operation_status', 'VARCHAR(20)'),
    ('operation_rule', 'VARCHAR(64)'),
    ('operation_evidence', 'TEXT'),
]


def migrate_transaction_operation_columns(engine: Engine) -> str:
    """transactions 补 M29/P1 操作标注五列（可空，只加列不回填）。

    存量行 NULL = 未标注（不编造来源/状态）；双引擎走 `_add_columns_if_missing`
    （PG ``ADD COLUMN IF NOT EXISTS``），须先于结构校验。
    """
    if not _table_exists(engine, 'transactions'):
        return '[SKIP] transactions 表不存在（空库，init_db 将按新模型建表）'
    added = _add_columns_if_missing(engine, 'transactions', _OPERATION_COLUMNS)
    if added:
        logger.info(f'[OK] transactions 增加操作标注列={added}（M29/P1）')
        return f'[OK] transactions 增加操作标注列={added}'
    return '[SKIP] transactions 操作标注列已存在'


__all__ = ['migrate_transaction_operation_columns']
