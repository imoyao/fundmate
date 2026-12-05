# -*- coding: utf-8 -*-
"""mcp_sync_tasks 的**删列**迁移（#3324）.

为什么另开文件而不是塞进 ``migrations_mcp.py``：那个文件已被
``scripts/guard_service_size.py`` 冻结在 121 行 / max_cc 3（只减不增），
加一个 60 行的函数必然顶破闸门。与 ``migrations_mcp`` ← ``migrations`` 的拆分同因。

删列与加列不同：加列走 ``_add_columns_if_missing`` 就够，删列必须处理
「引擎不支持 ``DROP COLUMN``」的退化路径——SQLite 3.35 之前没有这个语法，
而删不掉一列 NOT NULL 的结果不是「迁移失败」，是**每次 INSERT 都 500**。
"""

from loguru import logger
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from app.core import migrations as _migrations
from app.core.migrations import _is_postgres, _sqlite_drop_not_null, _table_exists

#: 待删列的宿主表（本模块目前只服务这一张，保持判据集中好读）
TABLE = 'mcp_sync_tasks'


def _columns(engine: Engine, table: str) -> dict:
    """列反射（``{列名: 列信息}``）。

    **走 migrations 模块的 ``inspect``**：``tests/core/migrations_pg_fake.py`` 只替换
    那一处引用，本模块若自己 ``from sqlalchemy import inspect`` 就绕过了假引擎，
    PG 分支用例会拿真 ``inspect`` 去反射假 engine，测不到 DDL 形态。
    """
    return {c['name']: c for c in _migrations.inspect(engine).get_columns(table)}


def migrate_mcp_sync_task_drop_force(engine: Engine) -> str:
    """删除 ``mcp_sync_tasks.force``（对账不写账本，没有「低置信仍要导入」）。

    ## 为什么必须删，不能只在模型里删

    ``create_all()`` 只增表、不改表：模型删了 ``force``，存量库那一列还在，而且
    是 ``NOT NULL``。ORM 的 INSERT 不再带它 ⇒ 每次建任务都撞
    ``IntegrityError: NOT NULL constraint failed: mcp_sync_tasks.force``，
    接口回 500「服务器内部错误」，前端只看到一句毫无线索的兜底文案
    （#3323 合并后真机第一次点「开始对账」就是这么炸的，时间 2026-11-29 15:17）。

    这件事推翻了 #3323 当时的判断——以为「表未在任何环境建过，直接删列不写迁移」。
    实际 #3318 合并后 dev 服务一重启就 ``create_all`` 建了表。**凡删列/改约束，
    都要假定存量库已经建过该表。**

    ## 两条路径

    - 主流：``ALTER TABLE ... DROP COLUMN``（SQLite ≥ 3.35 / PG 均支持）；
    - 退化：SQLite 太旧时不硬删，只**解除 NOT NULL**（整表重建）。列留在库里但
      INSERT 不再被拦，功能先恢复；日志提示手工清理。宁可留一列死字段，
      也不能让「点开始对账」直接 500。
    """
    if not _table_exists(engine, TABLE):
        return f'[SKIP] {TABLE} 表不存在（空库，init_db 将按新模型建表）'

    column = 'force'
    if column not in _columns(engine, TABLE):
        return f'[SKIP] {TABLE}.{column} 已删除'

    note = _drop_column(engine, column)

    # 收尾自校验：要么列没了，要么至少不再 NOT NULL——否则下一次 INSERT 还是 500
    after = _columns(engine, TABLE)
    if column in after and not after[column]['nullable']:
        raise RuntimeError(f'{TABLE}.{column} 仍为 NOT NULL，建任务会继续 500，迁移未生效')

    logger.info(f'[OK] {TABLE}.{column} 已清理（{note}）')
    return note


def _drop_column(engine: Engine, column: str) -> str:
    """真删；删不掉就退化为解除 NOT NULL（返回可直接落日志的说明）。"""
    if _is_postgres(engine):
        # PG 的 DROP COLUMN 不带 IF EXISTS 在列已不存在时报错，而本迁移要能重复执行
        with engine.connect() as conn:
            conn.execute(text(f'ALTER TABLE {TABLE} DROP COLUMN IF EXISTS {column}'))
            conn.commit()
        return f'[OK] 删除列 {column}（Postgres）'

    try:
        with engine.connect() as conn:
            conn.execute(text(f'ALTER TABLE {TABLE} DROP COLUMN {column}'))
            conn.commit()
        return f'[OK] 删除列 {column}'
    except OperationalError as exc:  # SQLite < 3.35 没有 DROP COLUMN
        logger.warning(f'[WARN] {TABLE}.{column} 无法直接删列（{exc.orig}），退化为解除 NOT NULL')
        degraded = _sqlite_drop_not_null(TABLE, column, engine)
        return f'[DEGRADED] {degraded}（列仍在，INSERT 已可用；建议手工 DROP）'
