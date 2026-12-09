# -*- coding: utf-8 -*-
"""演示家庭的**清除**（一键重置的一半）。

安全约束（都写进代码，不靠使用者的自觉）：
1. 只按 `family_id = <演示家庭>` 删——全表 `DELETE FROM x` 在本文件里不存在；
2. 演示家庭靠**名称**识别（`spec.DEMO_FAMILY_NAME`），找不到就什么都不做；
3. `id == 1` 一律拒绝（1 是真实主家庭，误删没有后悔药）；
4. 删除顺序按外键依赖排（见 `FAMILY_TABLES` 注释），不依赖 SQLite 的级联开关。
"""

from typing import Dict, List, Optional

from loguru import logger
from sqlalchemy import text
from sqlalchemy.orm import Session

from scripts.demo import spec

# 带 family_id 的 30 张表，按「子 → 父」顺序：被别的表引用越多的表排越后。
# 顺序错了两类报错：FK RESTRICT 直接失败，或留下悬空行（SQLite 不报错但页面 500）。
FAMILY_TABLES: tuple[str, ...] = (
    'transactions',
    'positions',
    'cleared_positions',
    'adjustment_logs',
    'discrepancies',
    'reconciliation_runs',
    'dividend_tax_acks',
    'dividend_targets',
    'ghost_duplicate_ignores',
    'pnl_daily_snapshots',
    'asset_snapshots',
    'asset_value_events',
    'position_import_meta',  # FK → ledgers RESTRICT，必须早于 ledgers
    'recurring_plans',  # FK → ledgers RESTRICT
    'strategy_signal_states',
    'target_allocations',
    'watchlist_alert_settings',
    'watchlist',
    'watchlist_groups',
    'watchlist_tag_defs',
    'notifications',
    'entitlements',
    'family_financial_plans',
    'periodic_review_reports',
    'fund_company_observations',
    'assets',
    'portfolios',
    'ledgers',
    'family_members',
)

# 挂在 user 上的表（删除家庭前先清，否则 users 行被 FK RESTRICT 挡住）
USER_TABLES: tuple[str, ...] = (
    'user_preferences',
    'user_usage',
    'agent_memory',
    'agent_session',
    'auth_audit',
    'mcp_account_links',
    'mcp_oauth_states',
    'mcp_sync_audits',
    'mcp_sync_tasks',
    'user_mcp_credentials',
)

# 自选的三张子表没有 family_id，只能按父行 id 删
_WATCHLIST_CHILD_SQL: tuple[tuple[str, str], ...] = (
    ('watchlist_item_tags', 'item_id'),
    ('watchlist_alerts', 'item_id'),
    ('watchlist_item_group', 'item_id'),
)


def find_demo_family(db: Session) -> Optional[int]:
    row = db.execute(
        text('SELECT id FROM families WHERE name = :n ORDER BY id LIMIT 1'),
        {'n': spec.DEMO_FAMILY_NAME},
    ).first()
    return int(row[0]) if row else None


def assert_deletable(family_id: int) -> None:
    if family_id == 1:
        raise SystemExit(
            '[demo] 拒绝操作 family_id=1：那是真实主家庭。本脚本只会删除名为「%s」的演示家庭。' % spec.DEMO_FAMILY_NAME
        )


def purge_family(db: Session, family_id: int) -> Dict[str, int]:
    """删除演示家庭的全部行，返回 {表名: 删除行数}。调用方负责 commit。"""
    assert_deletable(family_id)
    deleted: Dict[str, int] = {}

    for table in _WATCHLIST_CHILD_SQL:
        name, column = table
        result = db.execute(
            text(f'DELETE FROM {name} WHERE item_id IN (SELECT id FROM watchlist WHERE family_id = :f)'),
            {'f': family_id},
        )
        deleted[name] = result.rowcount or 0

    for table in FAMILY_TABLES:
        result = db.execute(text(f'DELETE FROM {table} WHERE family_id = :f'), {'f': family_id})
        deleted[table] = result.rowcount or 0

    user_ids = [
        int(row[0]) for row in db.execute(text('SELECT id FROM users WHERE family_id = :f'), {'f': family_id}).all()
    ]
    # 逐个 user_id 删，不用 `IN :tuple`：SQLite 下展开参数要显式 expanding，
    # 而这个脚本的重点是「不会误删」——多几条语句换掉一个隐式行为，划算。
    for table in USER_TABLES:
        count = 0
        for user_id in user_ids:
            result = db.execute(text(f'DELETE FROM {table} WHERE user_id = :u'), {'u': user_id})
            count += result.rowcount or 0
        deleted[table] = count
    db.execute(text('DELETE FROM users WHERE family_id = :f'), {'f': family_id})
    deleted['users'] = len(user_ids)
    db.execute(text('DELETE FROM families WHERE id = :f'), {'f': family_id})
    deleted['families'] = 1

    total = sum(deleted.values())
    logger.info('[demo] 已清除家庭 {}：共 {} 行', family_id, total)
    return deleted


def reset(db: Session) -> Dict[str, int]:
    """找演示家庭 → 清空 → commit。没有演示家庭时返回空 dict（幂等）。"""
    family_id = find_demo_family(db)
    if family_id is None:
        logger.info('[demo] 没有找到演示家庭，无需清除')
        return {}
    deleted = purge_family(db, family_id)
    db.commit()
    return deleted


def describe_tables() -> List[str]:
    """给 `--dry-run` 用：列出会被清理的表（不含行数）。"""
    return [name for name, _ in _WATCHLIST_CHILD_SQL] + list(FAMILY_TABLES) + list(USER_TABLES)
