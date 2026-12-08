# -*- coding: utf-8 -*-
"""浮亏标的计数（#2773 · 从 `cleared_cycles.py` 拆出，#3488 第二步）。

WHY 单独成模块
    它读的是**当前持仓**（`positions` + 净值 / 快照价），与「从流水 FIFO 聚合清仓
    周期」既不同表也不同口径，只是因为「胜率要跟它并列读」才一直寄居在
    `cleared_cycles.py` 里。拆出来后，聚合模块不再看起来像要碰持仓与净值。

    它仍然是 `summary.unrealized_count` 的**唯一**来源：清仓复盘页读胜率时，
    这个数是必须同时出现的限定条件，不是可选洞察（理由见下）。

WHY 这个数字必须和胜率同时出现
    胜率只统计**已清仓**周期。卖掉赚钱的算赢，套牢不卖的浮亏还挂在账上、
    不进分母 —— 于是胜率系统性偏乐观（同类产品那个 78% 胜率就是这个产物）。
    只写一句 caveat 而不并列数字，等于让用户自己骗自己。

口径（宁可不数，不许编）
    - 只算 ``ownership_status='active'`` 且 ``quantity > 0``：清仓行已进周期口径，
      影子 E 账户行（shadow）不属总资产，两者都不进这里；
    - 只算 ``valuation_mode='nav'``：balance 模式（投顾/理财人工录入市值）没有
      可独立核验的市价，拿 override 与成本比出来的「浮亏」不可信；
    - 场外取**库内最新净值**（一次批量，不联网）；场内用 ``current_price`` 快照。
      **取不到价就跳过，不回落成 0** —— 把 current_price=0 当市价，会让每只
      缺价持仓都变成「浮亏」；
    - 按身份键去重（产品级口径，与 `product_count` 一致）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from app.core.symbol_utils import symbol_identity


def _position_identity(position: Any) -> str:
    """持仓的身份键：优先读库内 `symbol_norm`，缺失时现算（#1662 单一真相源）。"""
    norm = getattr(position, 'symbol_norm', None)
    if norm:
        return norm
    try:
        return symbol_identity(getattr(position, 'symbol', None), getattr(position, 'asset_type', None))
    except Exception:  # noqa: BLE001 — 归一失败退空串，不参与计数
        return ''


def count_unrealized_losses(
    db,
    family_id: int = 1,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    include_cash_equivalents: bool = False,
) -> int:
    """当前持仓中**仍在浮亏**的标的数（#2773：胜率的样本选择偏差对冲）。

    口径与「为什么必须与胜率并列」见模块 docstring；这里只强调一条实现纪律：
    **取不到可信市价就跳过，不回落成 0**（否则每只缺价持仓都会被算成浮亏）。

    Returns:
        浮亏标的数（int，可为 0）。它是**点位事实**，与 `start_date` 窗口无关。
    """
    from app.core.asset_types import EXCLUDED_ASSET_TYPES
    from app.core.money import Money
    from app.domains.positions.models import Position
    from app.services.nav_service import NavService
    from app.services.pnl_service import position_pnl_cents
    from app.services.scope import filter_positions_by_scope

    query = db.query(Position).filter(
        Position.family_id == family_id,
        Position.ownership_status == 'active',
        Position.quantity > 0,
    )
    if not include_cash_equivalents:
        # NULL 的 asset_type 视为投资类（与 build_cleared_cycles 同口径）
        query = query.filter(Position.asset_type.is_(None) | Position.asset_type.not_in(EXCLUDED_ASSET_TYPES))
    # 账户 / 组合两档都收敛到 `scope.filter_positions_by_scope`（持仓侧唯一出口，
    # 组合档＝显式归属覆盖继承）；缓存已取出的持仓再做内存过滤，不必重查。
    scoped = filter_positions_by_scope(db, family_id, query.all(), ledger_id=ledger_id, portfolio_id=portfolio_id)
    positions = [p for p in scoped if (getattr(p, 'valuation_mode', None) or 'nav') == 'nav']
    if not positions:
        return 0

    identities = [_position_identity(p) for p in positions]
    otc_codes = sorted({i.split(':', 1)[1] for i in identities if i.startswith('OTC:')})
    navs = NavService.get_navs_at_or_before(db, otc_codes, date.today()) if otc_codes else {}

    losing: set = set()
    for position, identity in zip(positions, identities):
        if not identity:
            continue
        nav_yuan = None
        if identity.startswith('OTC:'):
            triple = navs.get(identity.split(':', 1)[1])
            if triple:
                # acc_nav 优先（含分红再投），缺失回落 unit_nav —— 与 post_clear 同口径
                nav_yuan = triple[1] if triple[1] is not None else triple[0]
        elif (getattr(position, 'current_price', None) or 0) > 0:
            nav_yuan = Money.price_units_to_yuan(position.current_price)
        if not nav_yuan or nav_yuan <= 0:
            continue  # 无可信市价 → 不判断盈亏，不把「缺数据」算成浮亏

        if position_pnl_cents(position, effective_nav_yuan=nav_yuan)['unrealized_pnl_cents'] < 0:
            losing.add(identity)

    return len(losing)
