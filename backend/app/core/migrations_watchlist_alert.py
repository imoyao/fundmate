# -*- coding: utf-8 -*-
"""`watchlist_alerts`：提醒规则归属从 `item_id` 迁到业务键（#3854）。

## 为什么单独一个模块

`migrations_watchlist.py` 的体量被 `scripts/guard_service_size.py` 冻结在基线
（lines 564 / max_func 73 / max_cc 15，只减不增）。本条迁移需要「加列 + 回填 +
改可空 + 去外键 + 建索引」四类动作，塞进去必然顶破基线。故按仓内既有范式
（`migrations_mcp_ledger_sync.py` / `migrations_ledger_sync.py`）放到新文件，
`migrations_watchlist.py` 只保留两个导出名与一次调用。

## 口径（#3854）

- 唯一归属键 = `(family_id, symbol, market, venue, asset_type, alert_type)`；
- `item_id` 降级为**可空兼容列**且**不再有外键**：删自选条目不得级联删规则
  （旧结构 `ON DELETE CASCADE` 静默丢提醒，正是本卡要修的形态）；
- 业务键列一律 **非 NULL**（空值存 `''`）：SQLite / PG 的 UNIQUE 都把 NULL 视为
  互不相等，留 NULL 会让「同家庭同标的同类型只有一行」静默失效；
- 回填来源 = `item_id → watchlist`（`watchlist` 的 `(family_id, symbol, market, venue)`
  唯一，故回填不会一对多）；回填不完 → **fail closed**（抛错 + 给修复 SQL），
  不带着半截键继续跑。

## 调用顺序（不可调）

- `migrate_watchlist_alert_business_key`：**必须早于 `_validate_schema`**
  （模型已有新列，库里没有就拒绝启动），故挂在 `migrations_watchlist.
  migrate_watchlist_user_domain_columns` 里；
- `migrate_watchlist_alert_indexes`：挂在 `database._migrate_user_watchlist_keys`
  （结构校验之后）——由本模块提供、`migrations_watchlist` 重导出，调用点零改动。

## 方言纪律

加列 / 建索引统一走 `core.migrations` 的 `_add_columns_if_missing` / `_ensure_index`
（PG 用 `IF NOT EXISTS`，SQLite 走等价路径）；改可空与去外键两侧各写一份：
SQLite 整表重建、PG 用 `ALTER COLUMN ... DROP NOT NULL` + `DROP CONSTRAINT`。
**不写「非 SQLite 就跳过」**——生产 user 域是 Postgres，跳过等于永远不迁移
（`scripts/guard_migrations_pg_aware.py` 会判红）。
"""

from __future__ import annotations

import re
from typing import List

from loguru import logger
from sqlalchemy import Engine, inspect, text

from app.core.migrations import _add_columns_if_missing, _ensure_index, _is_postgres, _table_exists

_TABLE = 'watchlist_alerts'

#: 业务键五列（`item_id` 之外）。market / venue / asset_type 带默认空串，避免存量行留 NULL。
_ALERT_KEY_COLUMNS = (
    ('family_id', 'INTEGER'),
    ('symbol', 'VARCHAR(50)'),
    ('market', "VARCHAR(10) DEFAULT ''"),
    ('venue', "VARCHAR(10) DEFAULT ''"),
    ('asset_type', "VARCHAR(20) DEFAULT ''"),
)

_BUSINESS_KEY = 'uq_watchlist_alert_business_key'
_SYMBOL_INDEX = 'ix_watchlist_alerts_symbol'
_FAMILY_INDEX = 'ix_watchlist_alerts_family_id'
_LEGACY_UNIQUE = 'uq_watchlist_alert_item_type'
_LEGACY_ITEM_INDEX = 'ix_watchlist_alerts_item'

#: 旧结构里 `item_id` 的外键片段（SQLite DDL 文本 / PG 约束各一套处理）。
_SQLITE_ITEM_FK = re.compile(
    r',?\s*FOREIGN\s+KEY\s*\(\s*item_id\s*\)\s*REFERENCES\s+watchlist\s*\([^)]*\)'
    r'(?:\s+ON\s+(?:DELETE|UPDATE)\s+[A-Z]+(?:\s+[A-Z]+)?)*',
    re.IGNORECASE,
)
_SQLITE_ITEM_NOT_NULL = re.compile(r'(\bitem_id\b\s+[A-Z]+(?:\(\d+(?:\s*,\s*\d+)?\))?)\s+NOT\s+NULL', re.IGNORECASE)

_BACKFILL_SQL = f"""
UPDATE {_TABLE} SET
    family_id = (SELECT w.family_id FROM watchlist w WHERE w.id = {_TABLE}.item_id),
    symbol = (SELECT w.symbol FROM watchlist w WHERE w.id = {_TABLE}.item_id),
    market = COALESCE((SELECT w.market FROM watchlist w WHERE w.id = {_TABLE}.item_id), ''),
    venue = COALESCE((SELECT w.venue FROM watchlist w WHERE w.id = {_TABLE}.item_id), ''),
    asset_type = COALESCE(LOWER((SELECT w.asset_type FROM watchlist w WHERE w.id = {_TABLE}.item_id)), '')
WHERE item_id IS NOT NULL
  AND (family_id IS NULL OR symbol IS NULL OR market IS NULL OR venue IS NULL OR asset_type IS NULL)
"""

_NORMALIZE_SQL = f"""
UPDATE {_TABLE} SET
    market = COALESCE(market, ''),
    venue = COALESCE(venue, ''),
    asset_type = COALESCE(LOWER(asset_type), '')
WHERE market IS NULL OR venue IS NULL OR asset_type IS NULL
"""

_ORPHAN_SQL = f"SELECT id FROM {_TABLE} WHERE family_id IS NULL OR symbol IS NULL OR symbol = '' ORDER BY id"

_DUPLICATE_SQL = f"""
SELECT family_id, symbol, market, venue, asset_type, alert_type, COUNT(*) AS n
FROM {_TABLE}
GROUP BY family_id, symbol, market, venue, asset_type, alert_type
HAVING COUNT(*) > 1
"""

_PG_ITEM_FK_SQL = """
SELECT con.conname
FROM pg_constraint con
JOIN pg_class rel ON rel.oid = con.conrelid
JOIN pg_attribute att ON att.attrelid = rel.oid AND att.attnum = ANY (con.conkey)
WHERE con.contype = 'f' AND rel.relname = 'watchlist_alerts' AND att.attname = 'item_id'
"""


def _canonicalize_market_venue(engine: Engine) -> int:
    """把存量行的 `market` / `venue` 归一到与持仓侧**同一个身份**（#3854）。

    存量自选行的 `market` 可能是空串（唯一键允许空串），而持仓侧的身份由
    `business_key.canonical_identity` / `normalize_for_position` 推出来；不归一的话
    同一只标的在两侧是两个键，「删了自选，持仓上配的规则仍认得出这只标的」就会失效。

    只补 `market` / `venue`，**不改写 symbol**：symbol 是通知 `source_key` 与消息上下文的
    锚点，改写会让历史通知对不上规则。幂等（已是规范形态则不发 DDL）。
    """
    # core → services 的**函数体内**延迟导入：导入期不建立分层反向依赖
    # （`tests/core/test_layer_direction.py` R1 的已登记安全写法）。
    from app.services.alerts.business_key import canonical_identity

    with engine.connect() as conn:
        rows = conn.execute(text(f'SELECT id, symbol, market, venue, asset_type FROM {_TABLE}')).fetchall()
        changed = 0
        for row_id, symbol, market, venue, asset_type in rows:
            identity = canonical_identity(symbol, market, venue, asset_type)
            if (identity[1], identity[2]) == ((market or ''), (venue or '')):
                continue
            conn.execute(
                text(f'UPDATE {_TABLE} SET market = :market, venue = :venue WHERE id = :id'),
                {'market': identity[1], 'venue': identity[2], 'id': row_id},
            )
            changed += 1
        conn.commit()
    return changed


def _sqlite_ddl(engine: Engine) -> str | None:
    if _is_postgres(engine):  # sqlite_master 只有 SQLite 有；PG 上查它必抛 UndefinedTable
        return None
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:t"), {'t': _TABLE}
        ).scalar()


def _sqlite_declares(engine: Engine, name: str) -> bool:
    """SQLite 的表内 UNIQUE 约束不会出现在 `get_indexes()` 的同名下，只能读 DDL 判重。"""
    ddl = _sqlite_ddl(engine) or ''
    return name in ddl


def _sqlite_rebuild_item_nullable(engine: Engine) -> str:
    """SQLite：`item_id` 去 NOT NULL + 去 `watchlist` 外键（整表重建，幂等）：读 DDL 改写后建 `_new`、按反射列拷贝、删旧改名、重放索引。

    `PRAGMA foreign_keys=OFF` 必须在事务外生效（仓内 `_sqlite_drop_not_null` 同法）。
    """
    with engine.connect() as conn:
        ddl = conn.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:t"), {'t': _TABLE}).scalar()
        if ddl is None:
            return f'[SKIP] {_TABLE} 表不存在（空库，create_all 将按新模型建表）'
        index_sql = [
            row[0]
            for row in conn.execute(
                text("SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL AND tbl_name=:t"),
                {'t': _TABLE},
            )
        ]
        has_fk = bool(_SQLITE_ITEM_FK.search(ddl))
        nullable = {c['name']: c['nullable'] for c in inspect(engine).get_columns(_TABLE)}
        if nullable.get('item_id') and not has_fk:
            return '[SKIP] item_id 已可空且无外键'

        new_ddl = _SQLITE_ITEM_NOT_NULL.sub(r'\1', ddl, count=1)
        new_ddl = _SQLITE_ITEM_FK.sub('', new_ddl, count=1)
        if _SQLITE_ITEM_FK.search(new_ddl):
            raise RuntimeError(f'{_TABLE} 的外键片段改写失败，请人工确认 DDL：\n{ddl}')
        new_ddl = re.sub(
            rf'CREATE\s+TABLE\s+"?{_TABLE}"?',
            f'CREATE TABLE {_TABLE}_new',
            new_ddl,
            count=1,
            flags=re.IGNORECASE,
        )
        if f'CREATE TABLE {_TABLE}_new' not in new_ddl:
            raise RuntimeError(f'{_TABLE} 重建 DDL 拼装失败：\n{ddl}')

        cols = [c['name'] for c in inspect(engine).get_columns(_TABLE)]
        col_list = ', '.join(cols)
        conn.execute(text('PRAGMA foreign_keys=OFF'))
        conn.execute(text(new_ddl))
        conn.execute(text(f'INSERT INTO {_TABLE}_new ({col_list}) SELECT {col_list} FROM {_TABLE}'))
        conn.execute(text(f'DROP TABLE {_TABLE}'))
        conn.execute(text(f'ALTER TABLE {_TABLE}_new RENAME TO {_TABLE}'))
        for sql in index_sql:
            conn.execute(text(sql))
        conn.commit()
    return f'[OK] {_TABLE}.item_id 已解除 NOT NULL 并去掉 watchlist 外键（SQLite 重建）'


def _pg_drop_item_nullable_and_fk(engine: Engine) -> str:
    """PG：`item_id` 去 NOT NULL + 删掉指向 `watchlist` 的外键（均幂等）。"""
    cols = {c['name']: c for c in inspect(engine).get_columns(_TABLE)}
    notes: List[str] = []
    with engine.connect() as conn:
        if not cols['item_id']['nullable']:
            conn.execute(text(f'ALTER TABLE {_TABLE} ALTER COLUMN item_id DROP NOT NULL'))
            notes.append('item_id 解除 NOT NULL')
        fk_names = [row[0] for row in conn.execute(text(_PG_ITEM_FK_SQL)).fetchall()]
        for name in fk_names:
            conn.execute(text(f'ALTER TABLE {_TABLE} DROP CONSTRAINT "{name}"'))
            notes.append(f'删除外键 {name}')
        conn.commit()
    after = {c['name']: c for c in inspect(engine).get_columns(_TABLE)}
    if not after['item_id']['nullable']:
        raise RuntimeError(f'{_TABLE}.item_id 仍为 NOT NULL（Postgres），迁移失败')
    return f'[OK] {_TABLE}（PG）：{"；".join(notes)}' if notes else '[SKIP] item_id 已可空且无外键（PG）'


def _assert_no_duplicates(engine: Engine) -> None:
    """建业务键唯一索引前的存量重复检查（house 范式：报明细 + 修复口径，不静默）。"""
    with engine.connect() as conn:
        rows = conn.execute(text(_DUPLICATE_SQL)).fetchall()
    if not rows:
        return
    detail = '\n'.join(
        f'  - family_id={r[0]} symbol={r[1]!r} market={r[2]!r} venue={r[3]!r} '
        f'asset_type={r[4]!r} alert_type={r[5]} 共 {r[6]} 行'
        for r in rows
    )
    raise RuntimeError(
        f'{_TABLE} 存在 {len(rows)} 组同业务键重复规则，唯一索引无法建立：\n{detail}\n'
        '修复（同一业务键只留 id 最小的一行；其余是历史重复写入，删掉不会丢「不同阈值」的信息，'
        '因为一条规则只保留一行阈值）：\n'
        f'  SELECT family_id, symbol, market, venue, asset_type, alert_type, MIN(id) AS keep, COUNT(*) '
        f'FROM {_TABLE} GROUP BY family_id, symbol, market, venue, asset_type, alert_type HAVING COUNT(*) > 1;\n'
        '  -- 核对后删掉 keep 以外的行，再重启（迁移会重跑）'
    )


def _ensure_alert_indexes(engine: Engine) -> None:
    """确保 5 个索引都在（幂等）。SQLite 表内 UNIQUE 已同名声明时不重复建；PG 不查 sqlite_master（#3927）。"""
    if _is_postgres(engine) or not _sqlite_declares(engine, _BUSINESS_KEY):
        _ensure_index(
            engine,
            _BUSINESS_KEY,
            f'CREATE UNIQUE INDEX IF NOT EXISTS {_BUSINESS_KEY} '
            f'ON {_TABLE} (family_id, symbol, market, venue, asset_type, alert_type)',
            table=_TABLE,
        )
    _ensure_index(
        engine,
        _SYMBOL_INDEX,
        f'CREATE INDEX IF NOT EXISTS {_SYMBOL_INDEX} ON {_TABLE} (family_id, symbol)',
        table=_TABLE,
    )
    _ensure_index(
        engine,
        _FAMILY_INDEX,
        f'CREATE INDEX IF NOT EXISTS {_FAMILY_INDEX} ON {_TABLE} (family_id)',
        table=_TABLE,
    )
    # 兼容保留：老 item 级唯一索引（item_id 为 NULL 的行天然不参与该约束）
    _ensure_index(
        engine,
        _LEGACY_UNIQUE,
        f'CREATE UNIQUE INDEX IF NOT EXISTS {_LEGACY_UNIQUE} ON {_TABLE} (item_id, alert_type)',
        table=_TABLE,
    )
    _ensure_index(
        engine,
        _LEGACY_ITEM_INDEX,
        f'CREATE INDEX IF NOT EXISTS {_LEGACY_ITEM_INDEX} ON {_TABLE} (item_id)',
        table=_TABLE,
    )


def migrate_watchlist_alert_business_key(engine: Engine) -> str:
    """watchlist_alerts 归属改业务键：补列 → 回填 → item_id 可空去 FK → 建索引（#3854）。

    幂等：列已存在则跳过加列；回填只补 NULL 行；可空 / 外键按反射与 DDL 判定；
    索引全部 `IF NOT EXISTS`（SQLite 表内同名约束则跳过）。

    失败一律显性：回填不完（孤儿规则）或有同业务键重复行 ⇒ 抛 `RuntimeError`
    并给修复 SQL —— 不允许带着半截键继续跑（那会让唯一键对一部分行静默失效）。
    """
    if not _table_exists(engine, _TABLE):
        return f'[SKIP] {_TABLE} 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, _TABLE, _ALERT_KEY_COLUMNS)
    with engine.connect() as conn:
        backfilled = conn.execute(text(_BACKFILL_SQL)).rowcount or 0
        normalized = conn.execute(text(_NORMALIZE_SQL)).rowcount or 0
        conn.commit()
    canonicalized = _canonicalize_market_venue(engine)

    with engine.connect() as conn:
        orphans = [row[0] for row in conn.execute(text(_ORPHAN_SQL)).fetchall()]
    if orphans:
        head = ', '.join(str(i) for i in orphans[:20])
        more = '' if len(orphans) <= 20 else f' 等 {len(orphans)} 行'
        raise RuntimeError(
            f'{_TABLE} 有 {len(orphans)} 行无法回填业务键（item_id 指向的自选行已不存在）：{head}{more}\n'
            '这些是旧结构下的孤儿规则，无法确定「它属于哪只标的」，迁移失败而不是猜：\n'
            f'  DELETE FROM {_TABLE} WHERE id IN ({head});\n'
            '  -- 核对后执行，或按业务键手工重建，再重启（迁移会重跑）'
        )

    if _is_postgres(engine):
        structure = _pg_drop_item_nullable_and_fk(engine)
    else:
        structure = _sqlite_rebuild_item_nullable(engine)

    _assert_no_duplicates(engine)
    _ensure_alert_indexes(engine)

    cols = {c['name'] for c in inspect(engine).get_columns(_TABLE)}
    missing = [name for name, _ in _ALERT_KEY_COLUMNS if name not in cols]
    if missing:
        raise RuntimeError(f'{_TABLE} 迁移后仍缺业务键列：{missing}')
    if not {c['name']: c for c in inspect(engine).get_columns(_TABLE)}['item_id']['nullable']:
        raise RuntimeError(f'{_TABLE}.item_id 迁移后仍为 NOT NULL')

    summary = (
        f'[OK] {_TABLE} 业务键就绪：加列 {added or "无"}；回填 {backfilled} 行；'
        f'归一 {normalized} 行；身份规范化 {canonicalized} 行；{structure}'
    )
    logger.info(summary)
    return summary


def migrate_watchlist_alert_indexes(engine: Engine) -> str:
    """`watchlist_alerts` 索引补齐（幂等；挂在结构校验之后的 `_migrate_user_watchlist_keys`）。

    覆盖业务键唯一索引与扫描用 `(family_id, symbol)` 索引，并保留旧的 item 级
    唯一索引 / 索引（兼容一版）。表不存在（空库）直接跳过——`create_all` 负责建表。
    """
    if not _table_exists(engine, _TABLE):
        return f'[SKIP] {_TABLE} 表不存在（空库，init_db 将按新模型建表）'
    _ensure_alert_indexes(engine)
    logger.info(f'[OK] {_TABLE} 提醒索引已就绪')
    return f'[OK] {_TABLE} 提醒索引已就绪'
