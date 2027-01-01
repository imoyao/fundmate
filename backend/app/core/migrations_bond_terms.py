# -*- coding: utf-8 -*-
"""M29/P2：convertible_bond_terms 转股期/强赎/摘牌日期列迁移（独立模块，避免堆厚既有文件）。"""

from loguru import logger
from sqlalchemy.engine import Engine

from app.core.migrations import _add_columns_if_missing, _table_exists

_BOND_TERM_DATE_COLUMNS = [
    ('transfer_start_date', 'DATE'),
    ('transfer_end_date', 'DATE'),
    ('cease_date', 'DATE'),
    ('redeem_notice_date', 'DATE'),
    ('delist_date', 'DATE'),
]


def migrate_convertible_bond_terms_dates(engine: Engine) -> str:
    """convertible_bond_terms 补转股期/强赎/摘牌日期列（可空、只加列不回填）。

    数据源：东财 RPT_BOND_CB_LIST（TRANSFER_START_DATE / TRANSFER_END_DATE / CEASE_DATE /
    NOTICE_DATE_HS|SH / DELIST_DATE）；缺来源数据的历史行留 NULL 由识别降级（不阻断）。
    """
    if not _table_exists(engine, 'convertible_bond_terms'):
        return '[SKIP] convertible_bond_terms 表不存在（空库，init_db 将按新模型建表）'
    added = _add_columns_if_missing(engine, 'convertible_bond_terms', _BOND_TERM_DATE_COLUMNS)
    if added:
        logger.info(f'[OK] convertible_bond_terms 增加日期列={added}（M29/P2）')
        return f'[OK] convertible_bond_terms 增加日期列={added}'
    return '[SKIP] convertible_bond_terms 日期列已存在'


__all__ = ['migrate_convertible_bond_terms_dates']
