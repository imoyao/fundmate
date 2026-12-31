# -*- coding: utf-8 -*-
"""把存量自选行上的元数据**复制**到业务键元数据表（#3855）。

## 口径

- **纯复制**：只 INSERT、不删旧字段/关联表——回滚只需回退代码；
- **幂等**：按业务键判重；已存在的行只**补空字段**（绝不覆盖用户在新表上改过的值），
  重复执行第二遍全部计数为 0；
- **身份归一**：与读写路径共用 `services/asset/asset_identity.canonical_identity`——
  存量自选行的 `market` 可能是空串，而持仓侧身份由代码推出，不归一就会同一只标的两个键；
- **只搬「有元数据的行」**：判据是四个字段任一非空 / 两张关联表有链接，
  避免给整张自选表造一批空元数据行（那等于把「按需存」变成「全量堆」）。

## 为什么放新模块

`core/migrations_watchlist.py` 的体量被 `scripts/guard_service_size.py` 冻结在基线；
本模块是这条迁移的**本体**，那个文件只保留一次调用与一个导入。
core → services 的导入放在**函数体内**（`tests/core/test_layer_direction.py` R1 的已登记安全写法）。
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from loguru import logger
from sqlalchemy import Engine, text

from app.core.migrations import _table_exists

_INSERT_METADATA = """
INSERT INTO asset_metadata
    (family_id, symbol, market, venue, asset_type,
     favorite, favorite_at, is_pinned, pinned_at, add_reason, notes, next_review_date,
     created_at, updated_at)
VALUES
    (:family_id, :symbol, :market, :venue, :asset_type,
     :favorite, :favorite_at, :is_pinned, :pinned_at, :add_reason, :notes, :next_review_date,
     CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
"""

_FIND_METADATA = """
SELECT id FROM asset_metadata
WHERE family_id = :family_id AND symbol = :symbol AND market = :market
  AND venue = :venue AND asset_type = :asset_type
"""

#: 只补空的文本/日期字段（布尔与日期列按「整行新建」处理，不做逐字段回填：
#: 目标行已存在即视为用户在新表上表达过意图，不替他改）
_FILLABLE_COLUMNS = ('add_reason', 'notes', 'next_review_date')


def _has_metadata_payload(row) -> bool:
    """自选行是否带元数据（四个字段任一非空）；关联表另行处理。"""
    return any(
        (row.favorite, row.is_pinned, (row.add_reason or '').strip(), (row.notes or '').strip(), row.next_review_date)
    )


def _upsert_metadata_rows(
    conn, rows, identity_of_item: Dict[int, tuple], linked_items: set
) -> Tuple[int, int, Dict[int, int]]:
    """逐行复制字段，返回 `(新建行数, 补空字段处数, item_id → metadata_id)`。"""
    copied = filled = 0
    metadata_id_of_item: Dict[int, int] = {}
    for row in rows:
        identity = identity_of_item[row.id]
        if not (_has_metadata_payload(row) or row.id in linked_items):
            continue
        params = {
            'family_id': row.family_id,
            'symbol': identity[0],
            'market': identity[1],
            'venue': identity[2],
            'asset_type': identity[3],
        }
        existing = conn.execute(text(_FIND_METADATA), params).fetchone()
        if existing is None:
            conn.execute(
                text(_INSERT_METADATA),
                {
                    **params,
                    'favorite': bool(row.favorite),
                    'favorite_at': row.favorite_at,
                    'is_pinned': bool(row.is_pinned),
                    'pinned_at': row.pinned_at,
                    'add_reason': row.add_reason,
                    'notes': row.notes,
                    'next_review_date': row.next_review_date,
                },
            )
            metadata_id = conn.execute(text(_FIND_METADATA), params).fetchone()[0]
            copied += 1
        else:
            metadata_id = existing[0]
            for column in _FILLABLE_COLUMNS:
                value = getattr(row, column)
                if value in (None, ''):
                    continue
                current = conn.execute(
                    text(f'SELECT {column} FROM asset_metadata WHERE id = :id'), {'id': metadata_id}
                ).scalar()
                if current in (None, ''):
                    conn.execute(
                        text(f'UPDATE asset_metadata SET {column} = :value WHERE id = :id'),
                        {'value': value, 'id': metadata_id},
                    )
                    filled += 1
        metadata_id_of_item[row.id] = metadata_id
    return copied, filled, metadata_id_of_item


def _copy_links(conn, table: str, key_column: str, pairs: List[Tuple[int, int]], id_map: Dict[int, int]) -> int:
    """复制一张关联表：`pairs` 是 `(item_id, 目标 id)`，返回新建条数。"""
    copied = 0
    for item_id, target_id in pairs:
        metadata_id = id_map.get(item_id)
        if metadata_id is None:
            continue
        exists = conn.execute(
            text(f'SELECT 1 FROM {table} WHERE metadata_id = :m AND {key_column} = :t'),
            {'m': metadata_id, 't': target_id},
        ).fetchone()
        if exists is None:
            conn.execute(
                text(f'INSERT INTO {table} (metadata_id, {key_column}) VALUES (:m, :t)'),
                {'m': metadata_id, 't': target_id},
            )
            copied += 1
    return copied


def _read_pairs(conn, engine: Engine, table: str, key_column: str) -> List[Tuple[int, int]]:
    if not _table_exists(engine, table):
        return []
    return [(row[0], row[1]) for row in conn.execute(text(f'SELECT item_id, {key_column} FROM {table}')).fetchall()]


def migrate_asset_metadata_copy(engine: Engine) -> str:
    """存量自选元数据 → 业务键元数据表（幂等、纯复制）。表不存在（空库）直接跳过。"""
    if not (_table_exists(engine, 'asset_metadata') and _table_exists(engine, 'watchlist')):
        return '[SKIP] asset_metadata / watchlist 表不存在（空库，create_all 将按新模型建表）'

    # core → services 的函数体内延迟导入：导入期不建立分层反向依赖（R1 已登记写法）
    from app.services.asset.asset_identity import canonical_identity

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                'SELECT id, family_id, symbol, market, venue, asset_type, favorite, favorite_at, '
                'is_pinned, pinned_at, add_reason, notes, next_review_date FROM watchlist'
            )
        ).fetchall()
        group_pairs = _read_pairs(conn, engine, 'watchlist_item_group', 'group_id')
        tag_pairs = _read_pairs(conn, engine, 'watchlist_item_tags', 'tag_id')

        identity_of_item = {
            row.id: canonical_identity(row.symbol, row.market, row.venue, row.asset_type) for row in rows
        }
        linked_items = {item_id for item_id, _ in group_pairs} | {item_id for item_id, _ in tag_pairs}
        copied, filled, id_map = _upsert_metadata_rows(conn, rows, identity_of_item, linked_items)
        copied_groups = _copy_links(conn, 'asset_metadata_groups', 'group_id', group_pairs, id_map)
        copied_tags = _copy_links(conn, 'asset_metadata_tags', 'tag_id', tag_pairs, id_map)
        conn.commit()

    if not (copied or filled or copied_groups or copied_tags):
        return '[SKIP] 无待复制的存量元数据（幂等：已复制过或本来就没有）'

    summary = (
        f'[OK] 元数据复制：新建 {copied} 行、补空字段 {filled} 处、'
        f'分组关联 {copied_groups} 条、标签关联 {copied_tags} 条'
    )
    logger.info(summary)
    return summary
