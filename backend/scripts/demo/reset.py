# -*- coding: utf-8 -*-
"""演示家庭的**清除**（一键重置的一半）。

安全约束（都写进代码，不靠使用者的自觉）：
1. 只按 `family_id = <演示家庭>` 删——全表 `DELETE FROM x` 在本文件里不存在；
2. 演示家庭靠**名称**识别（`spec.DEMO_FAMILY_NAME`），找不到就什么都不做；
3. `id == 1` 一律拒绝（1 是真实主家庭，误删没有后悔药）；
4. 删除顺序按外键依赖排（见 `FAMILY_TABLES` 注释），不依赖 SQLite 的级联开关；
5. **默认只清账目，不动账户本身**（`reset_ledger`）——演示账户是一个**真实账户**，
   用户在里面产生的对话、偏好、昵称编辑都属于「这个人」，不属于「这个月的账」。
   把 `users` 行删掉再新建等于换一个人：id 会变（前端 `VITE_DEMO_USER_ID` 失效）、
   历史会话与长期记忆一起消失。要连身份一起铲掉，走显式的 `purge`（`reset --purge`）。
6. **本文件只负责「清」，「回到初始状态」由 CLI 组合**：`reset` 命令默认在清空后
   立刻调用 `seed.seed()` 重播（`cli._run_seed`）。清完不播等于交付一个空账户，
   谁也不知道下一步该干什么——所以对外只暴露一个语义：重置 = 回到初始状态。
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

# 挂在 user 上的表（删除家庭前先清，否则 users 行被 FK RESTRICT 挡住）。
# 这些是**用户留痕**（对话 / 偏好 / 凭证 / 审计），只有 purge 才碰它们。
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

# 重置账目时**保留**的账户级表：它们是「这个账户是谁」，不是「这个账户有多少钱」。
# - entitlements：Pro 权益随账户走，重置一次就让演示账户掉回付费墙是荒谬的；
# - family_members：家庭成员档案（本人 / 配偶），属于账户结构；
# - users / families 不在 FAMILY_TABLES 里，天然不受账目重置影响（见 reset_ledger）。
KEPT_ON_RESET: tuple[str, ...] = ('entitlements', 'family_members')

# 账目重置清单 = 全部 family 表 - 上表。顺序沿用 FAMILY_TABLES（子 → 父）。
BUSINESS_TABLES: tuple[str, ...] = tuple(name for name in FAMILY_TABLES if name not in KEPT_ON_RESET)

# 自选子表的删除口径：(表名, WHERE 片段)。
# `watchlist_item_tags` / `watchlist_item_group` 没有 `family_id`，只能按父行 id 删；
# `watchlist_alerts` 自 #3854 起自带 `family_id`（规则可只挂在持仓上、`item_id` 为 NULL），
# 按父行 id 删会漏掉这些行，故它直接按家庭删。
_BY_PARENT_ITEM = 'item_id IN (SELECT id FROM watchlist WHERE family_id = :f)'
_WATCHLIST_CHILD_SQL: tuple[tuple[str, str], ...] = (
    ('watchlist_item_tags', _BY_PARENT_ITEM),
    ('watchlist_alerts', 'family_id = :f'),
    ('watchlist_item_group', _BY_PARENT_ITEM),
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


def _delete_watchlist_children(db: Session, family_id: int, deleted: Dict[str, int]) -> None:
    """删自选子表（必须先于 `watchlist` 本体）。

    口径见 `_WATCHLIST_CHILD_SQL`：两张关联表按父行 id 删，`watchlist_alerts` 按 `family_id`
    删（规则不再依赖自选行，`item_id` 可能为 NULL）。
    """
    for name, where in _WATCHLIST_CHILD_SQL:
        result = db.execute(
            text(f'DELETE FROM {name} WHERE {where}'),
            {'f': family_id},
        )
        deleted[name] = result.rowcount or 0


def reset_ledger(db: Session, family_id: int) -> Dict[str, int]:
    """**账目重置**：清掉 seed 剧本覆盖的业务数据，账户本身原样保留。

    保留什么、为什么（口径见模块 docstring 第 5 条）：
    - `families` / `users`：身份。删了重建会换 id，前端 `VITE_DEMO_USER_ID` 失效，
      用户改过的昵称 / 邮箱一起丢；
    - `family_members` / `entitlements`：账户结构与 Pro 权益（`KEPT_ON_RESET`）；
    - `USER_TABLES`（对话 / 长期记忆 / 偏好 / 凭证 / 审计）：用户留痕，
      只有 `purge_family` 才会碰。

    换句话说：这个函数让「账回到初始」，不让「人回到初始」。
    """
    assert_deletable(family_id)
    deleted: Dict[str, int] = {}

    _delete_watchlist_children(db, family_id, deleted)

    for table in BUSINESS_TABLES:
        result = db.execute(text(f'DELETE FROM {table} WHERE family_id = :f'), {'f': family_id})
        deleted[table] = result.rowcount or 0

    total = sum(deleted.values())
    logger.info('[demo] 账目已重置（账户与用户留痕保留）家庭 {}：共 {} 行', family_id, total)
    return deleted


def purge_family(db: Session, family_id: int) -> Dict[str, int]:
    """**彻底删除**整户（含身份与用户留痕）——只给显式的 `reset --purge` 用。"""
    assert_deletable(family_id)
    deleted: Dict[str, int] = {}

    _delete_watchlist_children(db, family_id, deleted)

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


def reset(db: Session, *, purge: bool = False) -> Dict[str, int]:
    """找演示家庭 → 清空 → commit。没有演示家庭时返回空 dict（幂等）。

    默认只重置账目（`reset_ledger`）；`purge=True` 才是原来的「整户铲掉」。
    演示账户是真实账户，默认路径必须保住身份与对话记录。

    注意本函数**不重播**。对外命令 `reset` 在清空后会立刻 seed（`cli._run_seed`），
    这才是用户看到的「重置 = 回到初始状态」；单独调用本函数只会得到空账目。
    """
    family_id = find_demo_family(db)
    if family_id is None:
        logger.info('[demo] 没有找到演示家庭，无需清除')
        return {}
    deleted = purge_family(db, family_id) if purge else reset_ledger(db, family_id)
    db.commit()
    return deleted


def describe_tables(purge: bool = False) -> List[str]:
    """给 `--dry-run` 用：列出会被清理的表（不含行数）。"""
    if purge:
        return [name for name, _ in _WATCHLIST_CHILD_SQL] + list(FAMILY_TABLES) + list(USER_TABLES)
    return [name for name, _ in _WATCHLIST_CHILD_SQL] + list(BUSINESS_TABLES)
