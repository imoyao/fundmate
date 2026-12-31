# -*- coding: utf-8 -*-
"""从持仓算出「市值 → 占比」：目标配比偏离计算的纯计算层（#2237）。

为什么单独成模块（2026-11-30）
------------------------------
`allocation.py` 被 `scripts/guard_service_size.py` 冻结在基线（241/49/13），
给目标配比加组合作用域后主文件顶破行数闸门。本文件承担的正是**与目标无关**的那一半：
把持仓聚合成「symbol → 市值」，再与目标逐项相减得到偏离条目。它不知道目标存在哪、
也不知道提醒怎么发——输入持仓与目标字典，输出条目列表。

`position_weights` 的取数口径
-----------------------------
1. **市值唯一口径**：一律走 `services/position/position_valuation.market_value_cents`，
   禁止在本模块重写（否则 `market_value_override` / balance 模式的持仓会被算错）。
2. **折 CNY 后再算占比**：配比是跨标的的相对关系，不同币种必须先折同一币种。
   `rate` 取 `core.constants.EXCHANGE_RATES`。
3. **净值取本地**：`allow_remote=False`——请求路径不得为拿净值阻塞首屏。
4. **作用域**：`portfolio_id=None` 是家庭全量；传组合时经 `filter_positions_by_scope`
   取该组合的持仓（显式指派优先、其次账户默认组合），与组合详情页**同一口径**。
   组合不存在 / 非本家庭 → 由该函数抛 ``ValueError``，调用方转 404。
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.constants import EXCHANGE_RATES
from app.domains.positions.models import Position
from app.services.common.position_scope import active_holdings
from app.services.common.scope import filter_positions_by_scope
from app.services.nav import NavService
from app.services.position.position_valuation import market_value_cents


def position_weights(
    db: Session, family_id: int, portfolio_id: Optional[int] = None
) -> tuple[int, dict[str, dict[str, Any]]]:
    """按 symbol 聚合市值（分，已折 CNY）与展示名，返回 (总市值, {symbol: 聚合行})。

    `portfolio_id` 为 None 时是家庭全量；传组合时经 `filter_positions_by_scope`
    取该组合的持仓（显式指派优先、其次账户默认组合），与组合详情页**同一口径**。
    组合不存在 / 非本家庭 → 由该函数抛 ``ValueError``，调用方转 404。
    """
    positions = active_holdings(db.query(Position).filter(Position.family_id == family_id)).all()
    if portfolio_id is not None:
        positions = filter_positions_by_scope(db, family_id, positions, portfolio_id=portfolio_id)
    if not positions:
        return 0, {}

    symbols = [p.symbol for p in positions if p.symbol]
    # allow_remote=False：请求路径不得为取净值阻塞首屏（position_aggregation 同口径）
    navs = NavService.get_latest_navs(db, symbols, allow_remote=False) if symbols else {}

    aggregated: dict[str, dict[str, Any]] = {}
    for pos in positions:
        symbol = pos.symbol
        if not symbol:
            continue
        rate = EXCHANGE_RATES.get(getattr(pos, 'currency', None) or 'CNY', 1.0)
        value = market_value_cents(pos, effective_nav_yuan=navs.get(symbol), rate=rate)
        bucket = aggregated.setdefault(
            symbol,
            {
                'symbol': symbol,
                'name': pos.name or symbol,
                'asset_type': pos.asset_type or '',
                'market_value_cents': 0,
            },
        )
        bucket['market_value_cents'] += value
        if not bucket.get('asset_type') and pos.asset_type:
            bucket['asset_type'] = pos.asset_type
        if not bucket.get('name') or bucket['name'] == symbol:
            if pos.name:
                bucket['name'] = pos.name

    total = sum(b['market_value_cents'] for b in aggregated.values())
    return total, aggregated


def build_items(
    aggregated: dict[str, dict[str, Any]],
    total: int,
    targets: dict[str, float],
    threshold_pct: float,
) -> list[dict[str, Any]]:
    """把「聚合行 × 目标」逐标的合成偏离条目（按 symbol 排序，输出稳定）。

    分母为 0 时占比记 0 而非除零；未设目标的标的 `deviation_pct` 为 None 且
    `breached=False`——「没定规矩」不该被判成「违反规矩」。
    """
    items: list[dict[str, Any]] = []
    for symbol in sorted(aggregated):
        bucket = aggregated[symbol]
        value = bucket['market_value_cents']
        weight = round(value / total * 100, 2) if total > 0 else 0.0
        target = targets.get(symbol)
        deviation = round(weight - target, 2) if target is not None else None
        items.append(
            {
                'symbol': symbol,
                'name': bucket['name'],
                'asset_type': bucket.get('asset_type', ''),
                'market_value_cents': value,
                'weight_pct': weight,
                'target_pct': target,
                'deviation_pct': deviation,
                'breached': bool(deviation is not None and abs(deviation) >= threshold_pct),
            }
        )
    return items
