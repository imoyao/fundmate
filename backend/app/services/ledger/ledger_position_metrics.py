# -*- coding: utf-8 -*-
"""账户详情持仓列表的市值口径（#3407 拆出，避免 ledger_service 越过体量基线）。

`market_value_override`（人工市值，整数分）优先于 `price × quantity`：
balance 品类（银行理财 / 投顾组合）quantity 恒为 0，只有 override 是真实市值；
其余品类 override 为空，仍按有效价 × 数量计算（与原有口径一致）。
"""

from app.core.money import Money
from app.domains.positions.models import Position


def position_market_value_cents(position, eff_price_units: int) -> int:
    """单行市值（分）：override 优先，否则 有效价 × 数量。"""
    override = getattr(position, 'market_value_override', None)
    if override is not None:
        return int(override)
    return Money.multiply_price_quantity(eff_price_units, position.quantity)


def balance_override_fields(position) -> dict:
    """持仓行附带的「人工市值 + 更新时间」字段（#3407 改市值/结清弹窗预填）。"""
    override = getattr(position, 'market_value_override', None)
    override_at = getattr(position, 'value_override_at', None)
    return {
        'market_value_override': Money.cents_to_yuan(override) if override is not None else None,
        'value_override_at': override_at.isoformat() if override_at else None,
    }


def total_position_market_value_cents(db, ledger_id: int, effective_price_units) -> int:
    """该账户全部持仓市值合计（分，行级 ROUND_HALF_UP，SQL 聚合有分位差异故用 Python）。"""
    total = 0
    for cp, qty, atype, sym, mvo in (
        db.query(
            Position.current_price,
            Position.quantity,
            Position.asset_type,
            Position.symbol,
            Position.market_value_override,
        )
        .filter(Position.ledger_id == ledger_id)
        .all()
    ):
        if mvo is not None:
            total += int(mvo)
        else:
            total += Money.multiply_price_quantity(effective_price_units(atype, sym, cp), qty)
    return total


__all__ = ['balance_override_fields', 'position_market_value_cents', 'total_position_market_value_cents']
