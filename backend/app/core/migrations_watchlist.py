# -*- coding: utf-8 -*-
"""watchlist 域表结构迁移：补列 / 唯一键 / 索引（#2469、#1286、#1362、#1491、#1508、#2689）。

为什么单独成模块：``core/migrations.py`` 拆分前 3014 行、被 ``scripts/guard_service_size.py``
冻结在基线，往里加函数必然顶破行数闸门；本文件承接 watchlist 一族（自选表本身 +
分组 + 标签 + 提醒），与 ``migrations_ledgers`` / ``migrations_snapshots`` 同范式。

## 调用顺序有语义，不能打乱

``init_db`` 按「补列 → venue 回填 → 唯一键两步升级 → 提醒索引」的次序调用：唯一键
需要 ``family_id`` 列、索引需要表存在，缺一步就会在 PG 上报「缺列」而拒绝启动。

## 方言纪律（#2534）

加列走 ``migrations._add_columns_if_missing`` / ``_add_column_sql``、建索引走
``_ensure_index``：PG 用 ``IF NOT EXISTS``，SQLite 走整表重建；**不写「非 SQLite 就跳过」**
——生产 user 域是 Postgres，跳过等于永远不迁移，``_validate_schema`` 会拒绝启动
（#2469 / #2532 两次生产停摆的根因）。

共享 helper 一律从 ``app.core.migrations`` 导入：``migrations.py`` 不反向导入本模块
（``database.py`` 分别导入两侧），故不构成循环。
"""

import re
from typing import List

from loguru import logger
from sqlalchemy import Engine, inspect, text

from app.core.migrations import (
    _add_column_sql,
    _add_columns_if_missing,
    _ensure_index,
    _is_postgres,
    _table_exists,
)

# ── user 域 watchlist 表补列（#2469）────────────────────────────────────────
#
# 生产 user 域（Supabase Postgres）上的 watchlist 三表是**旧结构**：
#   - watchlist_groups：缺 sort_order / is_visible / entity_type / family_id；
#   - watchlist_item_tags：缺 id（自增主键）。
# 后果：`_validate_schema` 判「库结构与模型不一致」→ init_db 直接拒绝启动
# → 每日调度（#1490）全线停摆（实测 run 39773356610，2026-10-22）。
#
# ⚠️ 与仓内既有 watchlist 迁移的关键区别：那些迁移都**只跑 SQLite**
# （「非 SQLite 引擎，列由 ORM 模型/迁移工具负责」）——而生产 user 域恰恰是 Postgres，
# 且没有任何工具会替它补列（Supabase 侧是手工建表）。**本条是第一条管 PG 侧的**
_WATCHLIST_GROUP_COLUMNS = (
    # (列名, 类型与默认值 DDL 片段)
    ('sort_order', 'INTEGER DEFAULT 0'),
    ('is_visible', 'BOOLEAN DEFAULT TRUE'),
    ('entity_type', "VARCHAR(20) DEFAULT 'ASSET'"),
    # family_id 来自 FamilyScopedMixin（default=1）：存量行按「默认家庭 1」收编，
    # 与该 mixin 的语义一致（默认家庭 1 兼容既有单用户数据）。
    ('family_id', 'INTEGER NOT NULL DEFAULT 1'),
)

#: watchlist_groups.family_id 的索引（模型声明 index=True → 默认名 ix_<表>_<列>）
_WATCHLIST_GROUP_FAMILY_INDEX = 'ix_watchlist_groups_family_id'

#: watchlist 终态唯一键的名字，与模型 `UniqueConstraint(..., name=...)` 完全一致
#: （PG 侧建的是同名唯一索引，SQLite 侧重建后表内是同名约束；两条路径因此同名可查）。
_WATCHLIST_FAMILY_UNIQUE_INDEX = 'uk_watchlist_family_symbol_market_venue'


def _add_id_serial_sql(table: str, is_pg: bool) -> str:
    """加自增主键列 SQL：PG 用 ``SERIAL``（自带序列默认值，新行自动取号）。"""
    if is_pg:
        return f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS id SERIAL'
    return f'ALTER TABLE {table} ADD COLUMN id INTEGER'


def _sqlite_rebuild_watchlist_item_tags(engine: Engine) -> str:
    """SQLite：给 watchlist_item_tags 补自增主键 id（SQLite 不许 ALTER 加主键列）。

    走标准重建流程：建新表 → 拷贝（id 取旧表 rowid，唯一且非空）→ 删旧 → 改名。
    旧 DDL 的其余部分（唯一约束、外键、列序）原样保留，只插入 id 列与主键。
    """
    with engine.connect() as conn:
        ddl = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='watchlist_item_tags'")
        ).scalar()
        if ddl is None:
            return '[SKIP] watchlist_item_tags 表不存在（空库，init_db 将按新模型建表）'
        # ⚠️ 不能用子串判断「id 是否已存在」：`item_id INTEGER NOT NULL` 里也含
        # `id INTEGER NOT NULL` —— 那会让「缺 id 的旧表」被误判成「已有 id」而跳过重建
        # （本迁移首版即如此，被收尾自校验当场抓住）。故按**列名**判断。
        if 'id' in {c['name'] for c in inspect(engine).get_columns('watchlist_item_tags')}:
            return '[SKIP] watchlist_item_tags.id 已存在'

        new_ddl = ddl.replace(
            'CREATE TABLE watchlist_item_tags',
            'CREATE TABLE watchlist_item_tags_new',
            1,
        )
        # 插入 id 列（紧跟表名后）与主键（追加在末尾括号前）
        new_ddl = new_ddl.replace(
            'CREATE TABLE watchlist_item_tags_new (',
            'CREATE TABLE watchlist_item_tags_new (id INTEGER NOT NULL, ',
            1,
        )
        if 'PRIMARY KEY' in new_ddl:
            # 旧表已有主键（可能是复合键）⇒ 只能追加 id，不能再加一个 PRIMARY KEY
            logger.warning('[watchlist_item_tags] 旧表已有主键，id 仅作为普通列补入（不覆盖既有主键）')
        else:
            new_ddl = re.sub(r'\)\s*$', ', PRIMARY KEY (id))', new_ddl, count=1)
        if not re.search(r'\bid\s+INTEGER\s+NOT\s+NULL', new_ddl):
            raise RuntimeError(f'watchlist_item_tags 重建 DDL 拼装失败：\n{ddl}')

        cols = [c['name'] for c in inspect(engine).get_columns('watchlist_item_tags')]
        if 'id' in cols:  # 竞态：别处已加
            return '[SKIP] watchlist_item_tags.id 已存在'
        col_list = ', '.join(cols)

        conn.execute(text('PRAGMA foreign_keys=OFF'))
        conn.execute(text(new_ddl))
        # id 取旧表 rowid：唯一且非空；SQLite 的 rowid 从 1 起
        conn.execute(
            text(
                f'INSERT INTO watchlist_item_tags_new (id, {col_list}) '
                f'SELECT rowid, {col_list} FROM watchlist_item_tags'
            )
        )
        conn.execute(text('DROP TABLE watchlist_item_tags'))
        conn.execute(text('ALTER TABLE watchlist_item_tags_new RENAME TO watchlist_item_tags'))
        conn.commit()
    return '[OK] watchlist_item_tags 已重建并补上 id 主键'


def _add_watchlist_group_columns(engine: Engine, inspector) -> str:
    """watchlist_groups 补齐四列（幂等）；返回一句可读状态，无需动作时返回空串。"""
    if 'watchlist_groups' not in set(inspector.get_table_names()):
        return 'watchlist_groups 表不存在（空库，交给 create_all 建表）'
    existing = {c['name'] for c in inspector.get_columns('watchlist_groups')}
    added: List[str] = []
    with engine.connect() as conn:
        for name, ddl in _WATCHLIST_GROUP_COLUMNS:
            if name in existing:
                continue
            conn.execute(text(_add_column_sql('watchlist_groups', name, ddl, _is_postgres(engine))))
            added.append(name)
        conn.commit()
    return f'watchlist_groups 加列 {added}' if added else ''


def _ensure_watchlist_item_tags_id(engine: Engine, inspector) -> str:
    """watchlist_item_tags 补自增主键 id（PG 走 SERIAL，SQLite 走整表重建）；幂等。"""
    if 'watchlist_item_tags' not in set(inspector.get_table_names()):
        return 'watchlist_item_tags 表不存在（空库，交给 create_all 建表）'
    existing = {c['name'] for c in inspector.get_columns('watchlist_item_tags')}
    if 'id' in existing:
        return 'watchlist_item_tags.id 已存在'
    if _is_postgres(engine):
        with engine.connect() as conn:
            # SERIAL = INTEGER + 序列默认值 + NOT NULL：存量行按 nextval 补号，新行自动取号
            conn.execute(text(_add_id_serial_sql('watchlist_item_tags', True)))
            conn.commit()
        return 'watchlist_item_tags 加 id 列（SERIAL）'
    return _sqlite_rebuild_watchlist_item_tags(engine)


#: watchlist_alerts 步进式持有收益率提醒新增两列（2026-12-19）。
#: 模型已加列，create_all 不替存量表加列，故必须在上层 `_validate_schema` 之前补齐。
_WATCHLIST_ALERT_COLUMNS = (
    ('step_pct', 'FLOAT'),
    ('last_triggered_value', 'FLOAT'),
)


def _add_watchlist_alert_columns(engine: Engine, inspector) -> str:
    """watchlist_alerts 补步进状态两列（幂等）；空库交给 create_all 建表。"""
    if 'watchlist_alerts' not in set(inspector.get_table_names()):
        return 'watchlist_alerts 表不存在（空库，交给 create_all 建表）'
    added = _add_columns_if_missing(engine, 'watchlist_alerts', _WATCHLIST_ALERT_COLUMNS)
    return f'watchlist_alerts 加列 {added}' if added else ''


def _verify_watchlist_columns(engine: Engine) -> None:
    """收尾自校验：目标列必须在，缺了直接抛错（迁移失败必须显性，不留半截状态）。"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if 'watchlist_groups' in tables:
        cols = {c['name'] for c in inspector.get_columns('watchlist_groups')}
        missing = [name for name, _ in _WATCHLIST_GROUP_COLUMNS if name not in cols]
        if missing:
            raise RuntimeError(f'watchlist_groups 补列后仍缺列：{missing}')
    if 'watchlist_item_tags' in tables:
        cols = {c['name'] for c in inspector.get_columns('watchlist_item_tags')}
        if 'id' not in cols:
            raise RuntimeError('watchlist_item_tags 补列后仍缺 id 列')
    if 'watchlist_alerts' in tables:
        cols = {c['name'] for c in inspector.get_columns('watchlist_alerts')}
        missing = [name for name, _ in _WATCHLIST_ALERT_COLUMNS if name not in cols]
        if missing:
            raise RuntimeError(f'watchlist_alerts 补列后仍缺列：{missing}')


def _ensure_watchlist_group_family_index(engine: Engine) -> None:
    """建 watchlist_groups.family_id 索引（**必须在自校验之后**）。

    顺序有讲究：列没补上时建索引会先炸一个「no such column」，报错误导
    （像是索引的问题），而真实原因是「列没加上」。自校验先跑，错误才说人话。
    """
    if 'watchlist_groups' not in set(inspect(engine).get_table_names()):
        return
    with engine.connect() as conn:
        conn.execute(
            text(f'CREATE INDEX IF NOT EXISTS {_WATCHLIST_GROUP_FAMILY_INDEX} ON watchlist_groups (family_id)')
        )
        conn.commit()


def migrate_watchlist_user_domain_columns(engine: Engine) -> str:
    """user 域 watchlist 三表补齐模型列（#2469）。

    ## 为什么需要

    生产 user 域（Supabase Postgres）上的 watchlist 表是**旧结构**：
    ``watchlist_groups`` 缺 ``sort_order`` / ``is_visible`` / ``entity_type`` / ``family_id``，
    ``watchlist_item_tags`` 缺 ``id``（自增主键）。
    于是 ``_validate_schema`` 判「库结构与模型不一致」并**拒绝启动**，
    每日调度（#1490）随之全线停摆——净值刷新、温度计、资产快照全部拿不到新数据。

    ## 与既有迁移的关键区别

    仓内既有的 watchlist 迁移都**只跑 SQLite**（注释写「非 SQLite 引擎，列由 ORM 模型 /
    迁移工具负责」）。但生产 user 域恰恰是 Postgres，而那套「迁移工具」在本仓并不存在
    （Supabase 侧是手工建表）——**这就是漂移一直没人补上的原因**。
    本迁移是**第一条管 PG 侧**的，故不能沿用「非 SQLite 就跳过」的写法。

    ## 做法

    - **只加列**：不改既有列、不删数据、不回填业务数据；
    - 已有列一律跳过（**幂等**，可重复跑）；
    - 新列带默认值，存量行按默认值收编（family_id=1 即「默认家庭」，与
      ``FamilyScopedMixin.default=1`` 一致）；
    - ``watchlist_item_tags.id``：PG 用 ``SERIAL``（自带序列默认值，新行自动取号）；
      SQLite 走「建新表→拷贝→删旧→改名」重建（SQLite 不许 ALTER 加主键列）；
    - **收尾自校验**：目标列必须在，缺了直接抛错——迁移失败必须显性，不留半截状态。
    """
    inspector = inspect(engine)
    notes = [
        note
        for note in (
            _add_watchlist_group_columns(engine, inspector),
            _ensure_watchlist_item_tags_id(engine, inspector),
            _add_watchlist_alert_columns(engine, inspector),
        )
        if note
    ]

    _verify_watchlist_columns(engine)
    _ensure_watchlist_group_family_index(engine)

    summary = '；'.join(notes)
    logger.info(f'[watchlist 补列] {summary}')
    return f'[OK] {summary}'


def migrate_watchlist_unique_key(engine: Engine) -> str:
    """自选表唯一键回归基线：(symbol, venue) → (symbol, market, venue)（#1286 / #1362 评审 #3）。

    防 000001 上证指数 vs 平安银行跨市场同码冲突。SQLite 不支持直接改约束，
    走「建新表→拷贝→删旧→改名」标准重建流程。

    ## PG 侧跳过的理由（#2689）

    本函数的目标 `(symbol, market, venue)` 是 SQLite 重建路径上的**中间形态**：紧随其后的
    :func:`migrate_watchlist_family_scoped_unique_key` 会再把它换成模型声明的终态
    `(family_id, symbol, market, venue)`。PG 支持 `ALTER TABLE ADD CONSTRAINT`，
    先在 PG 上建一遍中间键、下一条再删掉重建，纯属白跑 DDL，且两步之间若有并发写入，
    中间键反而会误伤（跨家庭同标的被拦）。故 PG 侧**直接由下一个迁移建终态**，
    这里只报一句可读的状态，不做任何 DDL —— 与「非 SQLite 就跳过」的区别在于：
    那条路径下**没人**建终态，这里有人建（见 helper
    :func:`_ensure_watchlist_family_unique_key_pg`）。
    """
    if _is_postgres(engine):
        return '[SKIP] PG 侧跳过中间形态唯一键 (symbol, market, venue)，终态由 family 维度迁移直接建'

    with engine.connect() as conn:
        ddl = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='watchlist'")).scalar()
        if ddl is None:
            return '[SKIP] watchlist 表不存在（空库，init_db 将按新约束建表）'
        if 'uk_watchlist_family_symbol_market_venue' in ddl:
            # 已是家庭维度唯一键（由 migrate_watchlist_family_scoped_unique_key 升级而来）：
            # 本迁移的目标（纳入 market）已包含在其中，直接跳过，避免误判为「结构异常」。
            return '[SKIP] 新唯一键（含 family_id）已存在，无需迁移'
        if 'uk_watchlist_symbol_market_venue' in ddl:
            return '[SKIP] 新唯一键已存在，无需迁移'
        if 'uk_watchlist_symbol_venue' not in ddl:
            raise RuntimeError(f'未找到旧约束 uk_watchlist_symbol_venue，watchlist 表结构异常，请人工确认：\n{ddl}')

        new_ddl = ddl.replace(
            'CONSTRAINT uk_watchlist_symbol_venue UNIQUE (symbol, venue)',
            'CONSTRAINT uk_watchlist_symbol_market_venue UNIQUE (symbol, market, venue)',
        )
        if new_ddl == ddl:
            # 无名约束兜底：UNIQUE (symbol, venue) 形态
            new_ddl = re.sub(
                r'UNIQUE\s*\(\s*symbol\s*,\s*venue\s*\)',
                'CONSTRAINT uk_watchlist_symbol_market_venue UNIQUE (symbol, market, venue)',
                ddl,
                count=1,
            )
        if new_ddl == ddl:
            raise RuntimeError(f'约束替换失败，watchlist 表结构：\n{ddl}')

        # 用当前表的真实列动态构造拷贝 SQL，避免模型增删列后硬编码列清单失效
        cols = [c['name'] for c in inspect(engine).get_columns('watchlist')]
        col_list = ', '.join(cols)

        new_ddl = new_ddl.replace('CREATE TABLE watchlist', 'CREATE TABLE watchlist_new', 1)
        conn.execute(text('PRAGMA foreign_keys=OFF'))
        conn.execute(text(new_ddl))
        conn.execute(text(f'INSERT INTO watchlist_new SELECT {col_list} FROM watchlist'))
        conn.execute(text('DROP TABLE watchlist'))
        conn.execute(text('ALTER TABLE watchlist_new RENAME TO watchlist'))
        conn.commit()

    with engine.connect() as conn:
        ddl2 = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='watchlist'")).scalar()
    idx = [i['name'] for i in inspect(engine).get_indexes('watchlist') if i.get('unique')]
    if 'uk_watchlist_symbol_market_venue' in (ddl2 or ''):
        logger.info(f'[OK] watchlist 唯一键已迁移为 (symbol, market, venue)；当前唯一索引: {idx}')
        return f'[OK] 唯一键已迁移为 (symbol, market, venue)；当前唯一索引: {idx}'
    raise RuntimeError('watchlist 唯一键迁移后校验失败')


def _ensure_watchlist_family_unique_key_pg(engine: Engine) -> str:
    """PG 侧建 watchlist 终态唯一键（幂等）：`CREATE UNIQUE INDEX IF NOT EXISTS`（#2689）。

    ## 为什么不复刻 SQLite 的整表重建

    PG 不需要重建：`ALTER TABLE ... ADD CONSTRAINT` 就能加约束。但它**没有
    `IF NOT EXISTS`** —— 重复执行报 `constraint already exists`，于是每次启动都得先
    反射再决定发不发 DDL，比一条幂等 DDL 更脆、也更难读。`CREATE UNIQUE INDEX IF NOT
    EXISTS` 语义等价（SQLAlchemy 在 PG 上把 `UniqueConstraint` 落地的也是一条唯一索引），
    天然幂等；索引名沿用模型里的约束名 `uk_watchlist_family_symbol_market_venue`，
    两条路径（SQLite 重建 / PG 建索引）因此「唯一键叫什么」一致。

    ## 为什么要先查重复行

    PG 上这个键**可能从未存在过**（两条迁移此前都在非 SQLite 上早退）。直接
    `CREATE UNIQUE INDEX` 会抛 `duplicate key value violates unique constraint`，
    只说「有重复」、不说哪几组各几行，运维还得自己写聚合 SQL。故先用标准 SQL 查出
    分组明细、显式抛错并给修复口径（与 `positions.symbol_norm` 同款处理）。

    ## NULL 口径

    唯一索引把 NULL 视为互不相等 ⇒ 键列含 NULL 的行本就不受该约束，检测时排除，
    只在日志里报数（这类行通常来自 venue 未回填的历史数据，由前一步
    :func:`migrate_watchlist_venue_not_null` 处理）。
    """
    if not _table_exists(engine, 'watchlist'):
        return '[SKIP] watchlist 表不存在（空库，init_db 将按新约束建表）'

    cols = {c['name'] for c in inspect(engine).get_columns('watchlist')}
    missing = [c for c in ('family_id', 'symbol', 'market', 'venue') if c not in cols]
    if missing:
        raise RuntimeError(
            f'watchlist 缺列 {missing}，无法建家庭维度唯一键；'
            '应由 migrate_watchlist_user_domain_columns 先补 family_id（init_db 的调用顺序已保证）'
        )

    key_cols = '(family_id, symbol, market, venue)'
    key_names = ('family_id', 'symbol', 'market', 'venue')
    not_null = ' AND '.join(f'{c} IS NOT NULL' for c in key_names)
    with engine.connect() as conn:
        nulls = conn.execute(text(f'SELECT COUNT(*) FROM watchlist WHERE NOT ({not_null})')).scalar() or 0
        dupes = conn.execute(
            text(
                'SELECT family_id, symbol, market, venue, COUNT(*) AS n FROM watchlist '
                f'WHERE {not_null} '
                'GROUP BY family_id, symbol, market, venue HAVING COUNT(*) > 1'
            )
        ).fetchall()

    if nulls:
        logger.warning(f'[watchlist 唯一键] {nulls} 行键列含 NULL，唯一索引对它们不生效（先跑 venue 回填）')
    if dupes:
        detail = '\n'.join(
            f'  - family_id={d[0]} symbol={d[1]!r} market={d[2]!r} venue={d[3]!r} 共 {d[4]} 行' for d in dupes
        )
        raise RuntimeError(
            f'watchlist 存在 {len(dupes)} 组「同家庭同标的」重复行，唯一键无法建立：\n{detail}\n'
            '修复（自选条目没有份额/成本口径，不需要合并计算，保留每组 id 最小的一行即可）：\n'
            '  SELECT family_id, symbol, market, venue, MIN(id) AS keep, COUNT(*) '
            'FROM watchlist GROUP BY family_id, symbol, market, venue HAVING COUNT(*) > 1;\n'
            '  -- 核对后删掉 keep 以外的行，再重启（迁移会重跑）'
        )

    created = _ensure_index(
        engine,
        _WATCHLIST_FAMILY_UNIQUE_INDEX,
        f'CREATE UNIQUE INDEX IF NOT EXISTS {_WATCHLIST_FAMILY_UNIQUE_INDEX} ON watchlist {key_cols}',
        table='watchlist',
    )
    if created:
        logger.info(f'[OK] watchlist 唯一键已建为 {key_cols}（PG）')
        return f'[OK] watchlist 唯一键已建为 {key_cols}（PG）'
    return '[SKIP] 家庭维度唯一键已存在，无需迁移'


def migrate_watchlist_family_scoped_unique_key(engine: Engine) -> str:
    """自选表唯一键补 family_id：(symbol, market, venue) → (family_id, symbol, market, venue)（#1491 评审阻断项）。

    watchlist 继承 FamilyScopedMixin（含 family_id），写入查重也按家庭维度
    （watchlist_service.create_watchlist_item 的 filter_by(..., family_id=family_id)）。
    唯一键不含 family_id 时：家庭 B 关注家庭 A 已关注的同一标的，应用层查重判定「不存在」，
    INSERT 却撞 DB 唯一约束 → IntegrityError(500)。即一个家庭关注过的标的，其他家庭再也加不进来。

    与前一个迁移同法：SQLite 不支持改约束，走「建新表→拷贝→删旧→改名」标准重建流程；
    **PG 侧走另一条路**（#2689）：不重建、直接建终态唯一索引，见
    :func:`_ensure_watchlist_family_unique_key_pg`。
    兼容两种前序形态：(symbol, market, venue) 与更旧的 (symbol, venue)。
    """
    if _is_postgres(engine):
        return _ensure_watchlist_family_unique_key_pg(engine)

    with engine.connect() as conn:
        ddl = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='watchlist'")).scalar()
        if ddl is None:
            return '[SKIP] watchlist 表不存在（空库，init_db 将按新约束建表）'
        if 'uk_watchlist_family_symbol_market_venue' in ddl:
            return '[SKIP] 家庭维度唯一键已存在，无需迁移'

        cols = [c['name'] for c in inspect(engine).get_columns('watchlist')]
        if 'family_id' not in cols:
            raise RuntimeError(f'watchlist 表无 family_id 列，结构异常，请人工确认：\n{ddl}')

        new_constraint = 'CONSTRAINT uk_watchlist_family_symbol_market_venue UNIQUE (family_id, symbol, market, venue)'
        new_ddl = ddl.replace(
            'CONSTRAINT uk_watchlist_symbol_market_venue UNIQUE (symbol, market, venue)',
            new_constraint,
        )
        if new_ddl == ddl:
            # 更早形态：(symbol, venue)（前一个迁移尚未跑）
            new_ddl = ddl.replace(
                'CONSTRAINT uk_watchlist_symbol_venue UNIQUE (symbol, venue)',
                new_constraint,
            )
        if new_ddl == ddl:
            # 无名约束兜底：UNIQUE (symbol, market, venue) / UNIQUE (symbol, venue)
            new_ddl = re.sub(
                r'UNIQUE\s*\(\s*symbol\s*,\s*m\w*\s*,\s*venue\s*\)',
                new_constraint,
                ddl,
                count=1,
            )
        if new_ddl == ddl:
            new_ddl = re.sub(
                r'UNIQUE\s*\(\s*symbol\s*,\s*venue\s*\)',
                new_constraint,
                ddl,
                count=1,
            )
        if new_ddl == ddl:
            raise RuntimeError(f'约束替换失败，watchlist 表结构：\n{ddl}')

        col_list = ', '.join(cols)

        new_ddl = new_ddl.replace('CREATE TABLE watchlist', 'CREATE TABLE watchlist_new', 1)
        conn.execute(text('PRAGMA foreign_keys=OFF'))
        conn.execute(text(new_ddl))
        conn.execute(text(f'INSERT INTO watchlist_new SELECT {col_list} FROM watchlist'))
        conn.execute(text('DROP TABLE watchlist'))
        conn.execute(text('ALTER TABLE watchlist_new RENAME TO watchlist'))
        conn.commit()

    with engine.connect() as conn:
        ddl2 = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='watchlist'")).scalar()
    if 'uk_watchlist_family_symbol_market_venue' in (ddl2 or ''):
        logger.info('[OK] watchlist 唯一键已迁移为 (family_id, symbol, market, venue)')
        return '[OK] 唯一键已迁移为 (family_id, symbol, market, venue)'
    raise RuntimeError('watchlist 家庭维度唯一键迁移后校验失败')


def migrate_watchlist_venue_not_null(engine: Engine) -> str:
    """自选表 venue 历史 NULL 回填空串（#1286 / #1362 评审 #6）。

    SQLite UNIQUE 中 NULL 互不相等：venue 为 NULL 会让 (symbol, market, venue)
    唯一键对这行静默失效（同码条目可重复插入）。模型已加 nullable=False + default=''，
    但存量库的历史 NULL 必须靠本迁移回填。

    只回填数据、不改表结构：SQLite 加 NOT NULL 需整表重建（风险高于收益），
    新写入由 ORM 的 default='' 保证非空，唯一键语义已能生效。

    回填 SQL 是标准 ``UPDATE``（两种引擎通用），故本迁移**全引擎执行**——
    生产 user 域是 Postgres，「非 SQLite 就跳过」会让存量 NULL 永远躺在库里
    （#2534；唯一键对这类行失效正是本迁移要修的问题）。
    """
    insp = inspect(engine)
    if 'watchlist' not in insp.get_table_names():
        return '[SKIP] watchlist 表不存在（空库，init_db 将按新模型建表）'
    if 'venue' not in [c['name'] for c in insp.get_columns('watchlist')]:
        return '[SKIP] watchlist 表无 venue 列，跳过'

    with engine.connect() as conn:
        res = conn.execute(text("UPDATE watchlist SET venue = '' WHERE venue IS NULL"))
        conn.commit()
        n = res.rowcount or 0
    if n:
        logger.info(f'[OK] watchlist venue NULL 回填空串 {n} 行（唯一键对存量数据恢复生效）')
        return f'[OK] venue NULL 回填空串 {n} 行'
    return '[SKIP] 无 venue 为 NULL 的历史数据'


def migrate_watchlist_name_snapshot(engine: Engine) -> str:
    """watchlist 补 name 名称快照列（#1508）。

    背景：自选展示名此前**不落库**，只在读取时由 ``resolve_display_name`` 跨
    funds / index_catalog / securities / convertible_bond_terms / advisor_portfolios /
    managers 六张**码空间重叠**的表按裸码反查（index_catalog 与 funds 同码重叠 258 条，
    000300 指数=沪深300 / funds=德邦德利货币A），任何一次「未命中就回退别表」的猜测
    都可能给出**错名**（#1497 / #1499 的根因）。本迁移补上快照列，让名称随产品一起落库。

    加入方式：走 ``_add_columns_if_missing``（PG 用 ``ADD COLUMN IF NOT EXISTS``，
    SQLite 裸 ALTER，幂等由「列已存在则跳过」保证）。**不再按引擎早退**——
    生产 user 域是 Postgres，而本仓没有任何工具会替它加列（#2534，
    #2469 / #2532 两次停摆的根因都是「非 SQLite 就跳过」）。

    历史行 ``name`` 为 NULL → 读取端自动落回反查链，行为与迁移前一致（不倒退）；
    随后的买入（``ensure_watchlist_for_positions``）会顺带回填（``positions.name``）。
    """
    if not _table_exists(engine, 'watchlist'):
        return '[SKIP] watchlist 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, 'watchlist', [('name', 'VARCHAR(100)')])
    if added:
        logger.info(f'[OK] watchlist 增加列: {added}')
        return f'[OK] 增加列 {added}'
    return '[SKIP] watchlist.name 快照列已存在'


def migrate_watchlist_alert_indexes(engine: Engine) -> str:
    """`watchlist_alerts` 补唯一索引（2026-11-08，自选提醒启用）。

    表建于自选域早期，但一直零写入零读者（死表），因此从未有唯一约束。
    本次启用后语义是「同一标的同一类型至多一行」，而 `create_all` **只给新表建约束、
    不给存量表补**——不补的话老库上应用层 upsert（先查后插）在并发下会插出两行，
    于是同一次越线会按两条规则各推一条通知。

    PG / SQLite 都支持 `CREATE UNIQUE INDEX IF NOT EXISTS`，无需方言分支；
    存量重复行（理论上不存在，因为从未有写入方）会在这里 fail，需人工确认——
    宁可启动失败，也不要带着重复规则继续推通知。
    """
    if not _table_exists(engine, 'watchlist_alerts'):
        return '[SKIP] watchlist_alerts 表不存在（空库，init_db 将按新模型建表）'

    _ensure_index(
        engine,
        'uq_watchlist_alert_item_type',
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_watchlist_alert_item_type ON watchlist_alerts (item_id, alert_type)',
        table='watchlist_alerts',
    )
    _ensure_index(
        engine,
        'ix_watchlist_alerts_item',
        'CREATE INDEX IF NOT EXISTS ix_watchlist_alerts_item ON watchlist_alerts (item_id)',
        table='watchlist_alerts',
    )
    logger.info('[OK] watchlist_alerts 提醒索引已就绪')
    return '[OK] watchlist_alerts 提醒索引已就绪'
