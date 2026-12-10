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
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.migrations import _add_columns_if_missing, _ensure_index, _table_exists
from app.core.time_utils import now_shanghai

#: 同账户仅一条 running 的部分唯一索引名。**必须**与 ``models/mcp_sync_task``
#: 里 ``Index`` 的名字一致：create_all（新库）与迁移（存量库）是两条建索引路径，
#: 名字不同就会出现两条等价索引，谁也说不清哪条在生效。
RUNNING_INDEX = 'uq_mcp_sync_task_running_account'

#: 建索引前合并并行任务时，给被合并行的收尾文案（它们对应的 worker 早已随进程消失）
MERGED_RUNNING_MESSAGE = '同一账户存在并行同步，本任务已合并（保留最新一条）'


def _collapse_duplicate_running(engine: Engine) -> int:
    """把同账户的重复 running 行收成 error（每个账户保留最新一条），返回条数。

    为什么必须先做：唯一索引在已有重复数据上创建会直接失败，而重复 running 恰恰
    是旧实现（先查后插）并发时留下的存量——不先收拾，升级会卡在启动。
    保留最新一条是因为它最可能是「真的还在跑」的那个（多进程/CLI 同时开库的场景）。
    """
    with engine.connect() as conn:
        result = conn.execute(
            text(
                "UPDATE mcp_sync_tasks SET status = 'error', error_message = :msg, finished_at = :now "
                "WHERE status = 'running' AND id NOT IN ("
                "  SELECT MAX(id) FROM mcp_sync_tasks WHERE status = 'running'"
                '  GROUP BY user_id, provider, account_group, upstream_account_id'
                ')'
            ),
            # 时间传 ISO 字符串：裸 SQL 的参数没有类型信息，sqlite3 不能直接绑 datetime
            {'msg': MERGED_RUNNING_MESSAGE, 'now': now_shanghai().replace(tzinfo=None).isoformat(sep=' ')},
        )
        conn.commit()
        return int(result.rowcount or 0)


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


def migrate_mcp_sync_task_started_at(engine: Engine) -> str:
    """mcp_sync_tasks 补 worker 认领列 started_at（模型已加、存量库没跟上）。

    背景：#3320 给任务行加了 CAS 认领列 ``started_at``（同一任务被重复 spawn 时
    只有把 NULL 写成时间的那一个能执行），但 ``create_all()`` 不给**已存在**的表
    加列，模型与老库于是漂移，``_validate_schema`` 拒绝启动。走
    ``_add_columns_if_missing`` 一次覆盖 SQLite 与 Supabase Postgres（#2534），
    幂等且自带加列后自校验。

    不回填：NULL 的正确语义就是「还没有 worker 认领」——老行是否真的跑过无法
    反推，硬塞 created_at 会把排队时间伪装成认领时间，CAS 反而失效。
    """
    if not _table_exists(engine, 'mcp_sync_tasks'):
        return '[SKIP] mcp_sync_tasks 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, 'mcp_sync_tasks', [('started_at', 'TIMESTAMP')])
    if added:
        logger.info('[OK] mcp_sync_tasks 增加 worker 认领列 started_at（存量行保持 NULL）')
        return f'[OK] 增加列 {added}'
    return '[SKIP] mcp_sync_tasks.started_at 已存在'


def migrate_mcp_sync_task_running_index(engine: Engine) -> str:
    """mcp_sync_tasks 补「同账户仅一条 running」的部分唯一索引（幂等的底座）。

    为什么必须走迁移、不能只靠模型：``create_all()`` 只为**缺失的表**建索引，
    表已经存在（#3318 上线过）就什么都不做——存量库里这条索引永远不会出现，
    应用层的去重便退回「先查后插」，也就是这次要修的那个竞态原样复现。而它不会
    以错误的形式出现：并发时静默多跑一次同步（上游多调一次、审计双写），
    谁也不会发现。所以这条索引是本 PR 的核心判据，必须确保它在老库上也真的建了。
    """
    if not _table_exists(engine, 'mcp_sync_tasks'):
        return '[SKIP] mcp_sync_tasks 表不存在（空库，init_db 将按新模型建表）'

    collapsed = _collapse_duplicate_running(engine)
    created = _ensure_index(
        engine,
        RUNNING_INDEX,
        f'CREATE UNIQUE INDEX IF NOT EXISTS {RUNNING_INDEX} '
        'ON mcp_sync_tasks (user_id, provider, account_group, upstream_account_id) '
        "WHERE status = 'running'",
        table='mcp_sync_tasks',
    )
    if created:
        logger.info(f'[OK] mcp_sync_tasks 建立同账户 running 唯一索引（合并并行任务 {collapsed} 条）')
        return f'[OK] 建索引 {RUNNING_INDEX}（合并并行任务 {collapsed} 条）'
    return f'[SKIP] {RUNNING_INDEX} 已存在'


def migrate_mcp_provider_tool_input_schema(engine: Engine) -> str:
    """mcp_provider_tools 补 input_schema 列（agent MCP 工具桥，2026-12-10）。

    背景：采样表原本只存 name / description，上游 inputSchema 在采样时被丢弃——
    agent 工具桥要按 #3326 教训「参数只信上游 schema」，schema 缺失的工具不暴露。
    存量行该列为 ``'{}'``：桥的装载逻辑对空 schema 不暴露，下次 verify 全量对齐后
    自然补齐，不回填、不猜。
    """
    if not _table_exists(engine, 'mcp_provider_tools'):
        return '[SKIP] mcp_provider_tools 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, 'mcp_provider_tools', [('input_schema', "TEXT NOT NULL DEFAULT '{}'")])
    if added:
        logger.info('[OK] mcp_provider_tools 增加 input_schema 列（agent MCP 工具桥）')
        return f'[OK] 增加列 {added}'
    return '[SKIP] mcp_provider_tools.input_schema 已存在'
