# -*- coding: utf-8 -*-
"""MCP 域表结构迁移（#3315 阶段②）.

为什么单独成模块：``core/migrations.py`` 已 3000+ 行、被 ``scripts/guard_service_size.py``
冻结在基线，新增函数必然顶破行数闸门；与 migrations_ledgers / migrations_agent /
migrations_snapshots 同范式，本文件只服务 mcp_sync_audits（后续 MCP 域迁移也归这里）。

加列一律走 ``migrations._add_columns_if_missing``（PG 用 ``ADD COLUMN IF NOT EXISTS``，
SQLite 裸 ALTER），幂等由「列已存在则跳过」保证——本仓没有 Alembic、
``create_all()`` 不给存量表加列（#2534），两种引擎都由本模块负责。
"""

from loguru import logger
from sqlalchemy.engine import Engine

from app.core.migrations import _add_columns_if_missing, _table_exists


def migrate_mcp_sync_audit_ledger(engine: Engine) -> str:
    """mcp_sync_audits 补 ledger_id 落点列（#3315 阶段②）。

    背景：同步审计 v1（#3304）只有「用了哪些上游账户」，没有「数据对到本地
    哪个账本」——落点是绑定关系（mcp_account_links）建立后才有的事实，审计行
    要可追溯就必须记**当时**的落点（绑定事后改绑不影响历史审计行的语义）。

    加入方式：走 ``_add_columns_if_missing``（PG 用 ``ADD COLUMN IF NOT EXISTS``，
    SQLite 裸 ALTER，幂等由「列已存在则跳过」保证）；历史行留 NULL = 该行
    产生于落点概念之前，读取端按「未绑定」处理（不倒退）。FK 约束不在此补
    （SQLite 改约束需整表重建，且只加列的迁移纪律不动既有约束——外键由
    读取端 join 时按 id 失效即空处理）。
    """
    if not _table_exists(engine, 'mcp_sync_audits'):
        return '[SKIP] mcp_sync_audits 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, 'mcp_sync_audits', [('ledger_id', 'INTEGER')])
    if added:
        logger.info('[OK] mcp_sync_audits 增加落点列 ledger_id（#3315）')
        return f'[OK] 增加列 {added}'
    return '[SKIP] mcp_sync_audits.ledger_id 已存在'
