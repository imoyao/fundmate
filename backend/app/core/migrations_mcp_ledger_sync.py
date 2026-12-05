# -*- coding: utf-8 -*-
"""账本同步（D140）的两步结构迁移：给审计行补「上游声明」列 + 清理被推翻的旁路表。

为什么另开文件而不是塞进 ``migrations_mcp.py``：那个文件已被
``scripts/guard_service_size.py`` 冻结在 121 行（只减不增），加一个带说明的
迁移函数必然顶破闸门；与 ``migrations_mcp_sync_task.py`` 的拆分同因。

本模块承接 D140 的两个动作，顺序有语义：**先能读，再清理**——万一清理那步
在部署里失败（例如表里真有数据），补列已经完成，应用仍可正常启动与读取。

这两列不是「新表」，而是让**既有审计行**能被按账户读取：
``upstream_account_id`` 提供精确条件（账户原本只存在于 ``accounts_json`` 的字符串里），
``summary_json`` 存几十字节的整数分摘要（``payload`` 是尾截断的原始报文，
超大账户会把汇总字段切掉）。账本页的「上次同步」由此投影，不另建快照表——
理由见 ``services/mcp/upstream_statement`` 模块头。
"""

from loguru import logger
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.migrations import _add_columns_if_missing, _table_exists


def migrate_mcp_sync_audit_statement(engine: Engine) -> str:
    """给 ``mcp_sync_audits`` 补 ``upstream_account_id`` 与 ``summary_json``。

    走 ``_add_columns_if_missing``（PG 用 ``ADD COLUMN IF NOT EXISTS``，SQLite 裸
    ALTER，幂等由「列已存在则跳过」保证）：本仓没有 Alembic、``create_all()`` 不给
    存量表加列（#2534），两种引擎都由本模块负责。

    不回填：NULL 的正确语义是「该行产生于本列之前，没有摘要」。读侧跳过这类行
    （账本页显示「还没有同步过」），不猜、也不从 ``payload`` 反解——反解会让读路径
    依赖上游报文结构与字段顺序，上游改一次字段就全线失真。
    """
    if not _table_exists(engine, 'mcp_sync_audits'):
        return '[SKIP] mcp_sync_audits 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(
        engine,
        'mcp_sync_audits',
        [('upstream_account_id', 'VARCHAR(100)'), ('summary_json', 'TEXT')],
    )
    if added:
        logger.info('[OK] mcp_sync_audits 增加上游声明列（D140，存量行保持 NULL）')
        return f'[OK] 增加列 {added}'
    return '[SKIP] mcp_sync_audits 上游声明列已存在'


#: D140 初版建的旁路表（已被同日复审推翻，表结构与口径都不该存在）
REJECTED_TABLE = 'mcp_account_snapshots'


def migrate_mcp_account_snapshots_cleanup(engine: Engine) -> str:
    """删掉 D140 初版建的 ``mcp_account_snapshots``（**仅当它为空**）。

    为什么必须删而不是留着：这张表与 ``asset_snapshots`` 构成两套「某日某账户
    总资产」，而它的数据又与审计行重复——留着就是给后来的查询者留一个选错口径的
    机会，正是它被推翻的理由本身。它的写入点已随返工移除，留着只会是一张越来越旧
    的孤儿表。

    为什么**非空就不删**：那意味着某次同步的声明只在这张表里有一份（初版没有把
    摘要写进审计行），删掉等于静默销毁唯一的证据。此时打 error 日志并保留表，
    交给人来判断——比「迁移成功但数据没了」好，也是本仓「拿不到输入 ≠ 没有违规」
    的同一种纪律（`guard_*` 失败态一律响亮）。

    为什么用裸 ``DROP TABLE`` 而不走 helper：``migrations`` 里没有删表通道（删列
    都单独成模块），而 ``DROP TABLE IF EXISTS`` 在 SQLite / PG 两侧语法一致，
    不需要方言分支（``guard_migrations_pg_aware`` 拦的是「非 SQLite 就跳过」）。
    """
    if not _table_exists(engine, REJECTED_TABLE):
        return f'[SKIP] {REJECTED_TABLE} 不存在（从未升级过初版，或已清理）'

    with engine.connect() as conn:
        count = int(conn.execute(text(f'SELECT COUNT(*) FROM {REJECTED_TABLE}')).scalar() or 0)
        if count:
            logger.error(
                f'[WARN] {REJECTED_TABLE} 有 {count} 行数据，拒绝删除：'
                '这些声明在审计行里没有副本，需人工确认后再删（见 D141 的返工说明）'
            )
            return f'[WARN] 保留 {REJECTED_TABLE}（{count} 行），需人工确认'
        conn.execute(text(f'DROP TABLE IF EXISTS {REJECTED_TABLE}'))
        conn.commit()
    logger.info(f'[OK] 已删除空表 {REJECTED_TABLE}（D140 返工）')
    return f'[OK] 已删除空表 {REJECTED_TABLE}'
