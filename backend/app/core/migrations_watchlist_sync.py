# -*- coding: utf-8 -*-
"""watchlist「自选同步」provenance 迁移（自选同步 S1）。

单独成模块的理由与 ``migrations_watchlist`` 同：``migrations_watchlist.py`` 已被
``scripts/guard_service_size.py`` 冻结在基线（只减不增），往里加函数必然顶破行数闸门。

口径：``database.init_db`` 在 ``_validate_schema`` **之前**调用本函数——``create_all``
不会替存量表加列，模型有列、库没列会直接拒绝启动（#2469 / #2532 两次生产停摆的根因）。

存量打标：一律 ``manual``。历史行**绝不能**落进任何同步来源，否则第一次
「解除同步 + 删除」会误删用户手工加的条目。
"""

from loguru import logger
from sqlalchemy import Engine, text

from app.core.migrations import _add_columns_if_missing, _table_exists

#: 五列各自的 DDL。``source`` 必须 NOT NULL DEFAULT，存量行才有确定的来源语义。
_COLUMNS = [
    ('source', "VARCHAR(40) NOT NULL DEFAULT 'manual'"),
    ('sync_state', 'VARCHAR(20)'),
    ('external_code', 'VARCHAR(50)'),
    ('synced_at', 'TIMESTAMP'),
    ('detached_at', 'TIMESTAMP'),
]


def migrate_watchlist_sync_provenance(engine: Engine) -> str:
    """补列 + 存量打标（幂等：列已存在直接跳过，不覆盖后续写入）。"""
    if not _table_exists(engine, 'watchlist'):
        return '[SKIP] watchlist 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, 'watchlist', _COLUMNS)
    if not added:
        return '[SKIP] watchlist 同步 provenance 列已存在'

    with engine.begin() as conn:
        conn.execute(text("UPDATE watchlist SET source = 'manual' WHERE source IS NULL OR source = ''"))
    logger.info(f'[OK] watchlist 自选同步 provenance 列已加: {added}')
    return f'[OK] 增加列 {added}'
