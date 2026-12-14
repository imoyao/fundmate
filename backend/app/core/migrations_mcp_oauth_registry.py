# -*- coding: utf-8 -*-
"""``mcp_oauth_clients.registered_redirect_uris`` 加列迁移（2026-12-10）。

另开文件的原因与 ``migrations_mcp_sync_task.py`` 相同：``migrations_mcp.py``
被体量闸门冻结，加函数必然顶破基线。加列必须走 ``migrations`` 的单一通道，
否则生产 user 域（Postgres）永远补不上列，``_validate_schema`` 直接拒启。

存量行的 NULL 不回填：它表示「注册时没记集合」，服务层据此自动重新 DCR，
比猜一个集合更可靠（见 ``services/mcp/oauth_registry.py``）。
"""

from loguru import logger
from sqlalchemy.engine import Engine

from app.core import migrations as _migrations

TABLE = 'mcp_oauth_clients'
COLUMN = 'registered_redirect_uris'


def migrate_mcp_oauth_client_redirect_uris(engine: Engine) -> str:
    """给 OAuth 注册结果表补上「注册时的回调集合」列；幂等。"""
    if not _migrations._table_exists(engine, TABLE):
        return f'[SKIP] {TABLE} 表不存在（空库由 create_all 按新模型建表）'
    added = _migrations._add_columns_if_missing(engine, TABLE, [(COLUMN, 'TEXT')])
    note = f'[OK] {TABLE}.{COLUMN} 已就绪' if added else f'[SKIP] {TABLE}.{COLUMN} 已存在'
    logger.info(note)
    return note
