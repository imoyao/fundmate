# -*- coding: utf-8 -*-
"""身份表的市场维度收编：交易所命名空间（SH/SZ/BJ/HK/CR）→ 契约市场（CN_A/CN_HK/CRYPTO）。

## 为什么需要

`services/asset/asset_identity.canonical_identity` 把身份四元组里的 `market` 段定为
**契约市场**（`CN_A` / `CN_HK` / `US` / `CRYPTO`）；交易所维度（沪/深/北）由 `symbol`
前缀携带，入口仍是 `watchlist.market` 里存 normalizer 命名空间的存量自选行（跨域冗余键
契约，不能改）。存量 `watchlist_alerts` / `asset_metadata` / `watchlist_event_subscriptions`
有一批行把 `SH` / `SZ` 写进了 `market` 列；不迁移的话新口径读出的身份与存量行对不上
（同一只标的的规则会被判成两个业务键）。

## 口径

- 逐行按 `canonical_identity` 重算 `(market, venue)`，只补身份列，不改 `symbol`；
- 更新前先做**归一后冲突检查**：归一后出现同业务键重复行 ⇒ 抛 `RuntimeError`
  列明细与修复 SQL（不猜删哪行）；幂等：已是契约市场则一行不改；
- 表不存在（空库）直接跳过。
"""

from __future__ import annotations

from sqlalchemy import Engine, inspect, text

from app.core.migrations import _table_exists

#: (表名, 业务键里除身份四段之外的列；`None` 表示无额外列)
_IDENTITY_TABLES = (
    ('watchlist_alerts', 'alert_type'),
    ('asset_metadata', None),
    ('watchlist_event_subscriptions', 'event_type'),
)


def _duplicate_detail(table: str, key: tuple[tuple, int]) -> str:
    identity_key, first_id = key
    return (
        f'{table} 归一后有重复业务键 {identity_key!r}（至少 id={first_id} 与另一行冲突）：\n'
        '  按业务键保留 id 最小的一行、删掉其余历史重复行后重启（迁移会重跑）：\n'
        f'  SELECT family_id, symbol, market, venue, asset_type, MIN(id) AS keep, COUNT(*) '
        f'FROM {table} GROUP BY family_id, symbol, market, venue, asset_type HAVING COUNT(*) > 1;'
    )


def _migrate_table(engine: Engine, canonical_identity, table: str, extra_column: str | None) -> int:
    """收敛单表；返回改写的行数（0 = 无需改动 / 幂等）。"""
    cols = {c['name'] for c in inspect(engine).get_columns(table)}
    needed = {'id', 'family_id', 'symbol', 'market', 'venue', 'asset_type'}
    if extra_column:
        needed.add(extra_column)
    missing = sorted(needed - cols)
    if missing:
        return 0

    extra_select = f', {extra_column}' if extra_column else ''
    with engine.connect() as conn:
        rows = conn.execute(
            text(f'SELECT id, family_id, symbol, market, venue, asset_type{extra_select} FROM {table}')
        ).fetchall()
        final_keys: dict[tuple, int] = {}
        plans: list[tuple[int, str, str]] = []
        for row in rows:
            row_id, family_id, symbol, market, venue, asset_type = row[:6]
            extra_value = row[6] if extra_column else ''
            identity = canonical_identity(symbol, market, venue, asset_type)
            new_market, new_venue = identity[1], identity[2]
            final_key = (family_id, identity[0], new_market, new_venue, identity[3], extra_value)
            if final_key in final_keys:
                raise RuntimeError(_duplicate_detail(table, (final_key, final_keys[final_key])))
            final_keys[final_key] = row_id
            if (new_market, new_venue) != ((market or ''), (venue or '')):
                plans.append((row_id, new_market, new_venue))
        for row_id, new_market, new_venue in plans:
            conn.execute(
                text(f'UPDATE {table} SET market = :market, venue = :venue WHERE id = :id'),
                {'market': new_market, 'venue': new_venue, 'id': row_id},
            )
        conn.commit()
    return len(plans)


def migrate_identity_market_to_contract(engine: Engine) -> str:
    """把身份表的 `market` 收编为契约市场（幂等；冲突显性失败）。"""
    # core → services 的函数体内延迟导入：导入期不建立分层反向依赖
    from app.services.asset.asset_identity import canonical_identity

    notes: list[str] = []
    for table, extra_column in _IDENTITY_TABLES:
        if not _table_exists(engine, table):
            continue
        changed = _migrate_table(engine, canonical_identity, table, extra_column)
        if changed:
            notes.append(f'{table} 归一 {changed} 行')
    if not notes:
        return '[SKIP] 身份表 market 已是契约市场（幂等）'
    return '[OK] ' + '；'.join(notes)
